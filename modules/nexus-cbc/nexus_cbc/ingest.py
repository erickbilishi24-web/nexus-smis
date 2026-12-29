"""ZIP ingestion: extract archive safely, inventory documents, detect problems, load the curriculum database."""
import hashlib, io, os, re, zipfile, json, tempfile, shutil
from collections import defaultdict
from . import db, extract
from .learn import engine

MAX_MEMBER_BYTES = 300 * 1024 * 1024
MAX_FILES = 5000
SUPPORTED = (".pdf",)
CONVERTIBLE = (".docx", ".doc")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def safe_extract(zpath, dest, depth=0, log=None):
    """Extract zip without trusting member names (zip-slip / zip-bomb guard). Nested zips are expanded (max depth 2)."""
    log = log if log is not None else []
    files = []
    with zipfile.ZipFile(zpath) as z:
        infos = z.infolist()
        if len(infos) > MAX_FILES:
            raise ValueError(f"archive has {len(infos)} entries (limit {MAX_FILES})")
        for zi in infos:
            if zi.is_dir() or zi.filename.startswith("__MACOSX/") or os.path.basename(zi.filename).startswith("._"):
                continue
            name = zi.filename.replace("\\", "/")
            target = os.path.normpath(os.path.join(dest, name))
            if not target.startswith(os.path.abspath(dest) + os.sep) and os.path.abspath(target) != os.path.abspath(dest):
                if not os.path.abspath(target).startswith(os.path.abspath(dest) + os.sep):
                    log.append({"member": name, "issue": "unsafe_path_skipped"}); continue
            if zi.file_size > MAX_MEMBER_BYTES:
                log.append({"member": name, "issue": "too_large_skipped", "size": zi.file_size}); continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            try:
                with z.open(zi) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
            except Exception as e:  # corrupted member
                log.append({"member": name, "issue": "corrupt_member", "detail": str(e)[:120]}); continue
            if name.lower().endswith(".zip") and depth < 2:
                nested = os.path.splitext(target)[0] + "_unzipped"
                try: files += safe_extract(target, nested, depth + 1, log)
                except Exception as e: log.append({"member": name, "issue": "corrupt_nested_zip", "detail": str(e)[:120]})
            else:
                files.append((name, target))
    return files


def inventory(paths_or_zip, workdir):
    """Return list of candidate files [(member_name, abs_path)] and a log of extraction problems."""
    log = []
    if os.path.isdir(paths_or_zip):
        files = []
        for root, _, fs in os.walk(paths_or_zip):
            for f in fs:
                p = os.path.join(root, f); files.append((os.path.relpath(p, paths_or_zip), p))
    elif zipfile.is_zipfile(paths_or_zip):
        files = safe_extract(paths_or_zip, workdir, log=log)
    elif paths_or_zip.lower().endswith(".pdf"):
        files = [(os.path.basename(paths_or_zip), paths_or_zip)]
    else:
        raise ValueError("input must be a .zip, a .pdf or a folder")
    return files, log


def ingest(source, con=None, workdir=None, report_dir="data/out", store_dir=None):
    """Full pipeline. Returns the ingestion report dict (also written to report_dir)."""
    con = con or db.connect()
    own = workdir is None
    workdir = workdir or tempfile.mkdtemp(prefix="nexus_zip_")
    files, extract_log = inventory(source, workdir)
    report = {"source": os.path.basename(source), "extraction_problems": extract_log, "documents": [], "skipped": [],
              "totals": {}}
    seen_hash, seen_key = {}, defaultdict(list)
    def _edition_rank(item):
        """newest published edition first, so the newest design of every grade + learning area becomes the active one and older editions are kept as inactive versions"""
        member, path = item
        if os.path.splitext(path)[1].lower() != ".pdf": return (0, os.path.basename(member), member)
        try:
            from . import identify
            ed = identify.identify(identify.cover_text(path), os.path.basename(member))["edition"] or 0
        except Exception: ed = 0
        return (-ed, os.path.basename(member), member)     # same edition: the lower library number (main series) wins
    for member, path in sorted(files, key=_edition_rank):
        ext = os.path.splitext(path)[1].lower()
        entry = {"member": member, "status": None, "issues": []}
        if ext not in SUPPORTED:
            entry["status"] = "skipped"
            entry["issues"].append("unsupported_type:" + ext if ext not in CONVERTIBLE else "word_document_convert_to_pdf_first")
            report["skipped"].append(entry); continue
        h = sha256(path); entry["sha256"] = h[:16]
        if h in seen_hash:
            entry["status"] = "duplicate"; entry["issues"].append(f"identical_to:{seen_hash[h]}")
            report["skipped"].append(entry); continue
        seen_hash[h] = member
        ex = con.execute("SELECT id FROM curriculum_document WHERE sha256=?", (h,)).fetchone()
        if ex:
            entry["status"] = "already_ingested"; entry["doc_id"] = ex["id"]
            report["documents"].append(entry); continue
        try:
            P = engine.parse_any(path, os.path.basename(member))
        except Exception as e:
            entry["status"] = "unreadable"; entry["issues"].append("parse_error:" + str(e)[:150])
            report["skipped"].append(entry); continue
        if not P.subs:
            entry["status"] = "no_curriculum_found"
            entry["issues"].append("no sub-strand tables detected (scanned image PDF or unfamiliar layout?)")
            report["skipped"].append(entry); continue
        key = (P.meta.get("grade"), (P.meta.get("learning_area") or "").lower(), P.meta.get("version"))
        seen_key[key].append(member)
        if len(seen_key[key]) > 1:
            entry["issues"].append(f"same grade/area/version as {seen_key[key][0]} (kept as separate record, review)")
        doc_id = load(con, P, member, h, store_dir, path)
        errs = [f for f in P.flags if f[0] == "error"]
        entry.update(status="ingested_with_errors" if errs else "ingested", doc_id=doc_id, grade=P.meta.get("grade"),
                     learning_area=P.meta.get("learning_area"), version=P.meta.get("version"), pages=P.meta.get("pages"),
                     sub_strands=len(P.subs), official_lessons=sum(s["lessons"] or 0 for s in P.subs),
                     flags={sev: sum(1 for f in P.flags if f[0] == sev) for sev in ("error", "warning", "info")})
        report["documents"].append(entry)
    docs = [d for d in report["documents"] if d.get("doc_id")]
    report["totals"] = {"documents_ingested": sum(1 for d in docs if d["status"].startswith("ingested")),
                        "skipped_or_problem": len(report["skipped"]),
                        "sub_strands": sum(d.get("sub_strands", 0) for d in docs),
                        "official_lessons": sum(d.get("official_lessons", 0) for d in docs)}
    os.makedirs(report_dir, exist_ok=True)
    with open(os.path.join(report_dir, "ingestion_report.json"), "w") as f: json.dump(report, f, indent=2)
    with open(os.path.join(report_dir, "ingestion_report.md"), "w") as f: f.write(render_report(report))
    if own: shutil.rmtree(workdir, ignore_errors=True)
    return report


def load(con, P, member, h, store_dir=None, src_path=None):
    """Store a parsed design. A Pre-Primary design is stored as its five learning activities (see pp_split); returns the first document id."""
    from . import pp_split
    parts = pp_split.split(P)
    if not parts: return _load_one(con, P, member, h, store_dir, src_path)
    ids = []
    for i, (area, Q) in enumerate(parts):
        ids.append(_load_one(con, Q, member, h if i == 0 else f"{h}:{area}", store_dir, src_path))
    return ids[0]


def _load_one(con, P, member, h, store_dir=None, src_path=None):
    m = P.meta
    fam = db._fam(m.get("grade"), m.get("learning_area"))
    prior = con.execute("SELECT MAX(version_no) v, SUM(is_active) a FROM curriculum_document WHERE family_key=?", (fam,)).fetchone()
    pe = con.execute("SELECT MAX(edition) e FROM curriculum_document WHERE family_key=? AND is_active=1", (fam,)).fetchone()
    prior_ed = pe["e"] if pe else None
    first = not prior["v"] or not prior["a"]          # a replacement for an existing design never becomes active by itself: it must be trained
    cur = con.execute("""INSERT INTO curriculum_document(file_name,zip_member,sha256,grade,learning_area,curriculum_version,pages,status,issues,ingested_at,
                      family_key,version_no,is_active,uploaded_at,train_status,edition,cover_notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (os.path.basename(member), member, h, m.get("grade"), m.get("learning_area"), m.get("version"), m.get("pages"),
                       "extracted", db.j([f[1] for f in P.flags if f[0] == "error"]), db.now(), fam, (prior["v"] or 0) + 1, 1 if first else 0, db.now(),
                       "extracted" if first else ("older_edition" if (m.get("edition") and prior_ed and m["edition"] < prior_ed) else "uploaded"),
                       m.get("edition"), db.j(m.get("cover_notes") or [])))
    doc = cur.lastrowid
    if m.get("area_resources"): con.execute("UPDATE curriculum_document SET area_resources=? WHERE id=?", (db.j(m["area_resources"]), doc))
    if store_dir and src_path:
        dest = os.path.join(store_dir, fam.replace("|", "_").replace(" ", "-")[:60]); os.makedirs(dest, exist_ok=True)
        fp = os.path.join(dest, h[:16] + ".pdf"); shutil.copyfile(src_path, fp)
        con.execute("UPDATE curriculum_document SET file_path=? WHERE id=?", (fp, doc))
    load_structure(con, doc, P)
    # Grade 10-12 designs do not state per-sub-strand lesson counts; apply only
    # the explicit, editable school allocation and label it as non-KICD data.
    from . import g11
    g11.allocate_if_missing(con, doc)
    return doc


def load_structure(con, doc, P):
    """Write a parsed design's strands/sub-strands/outcomes/experiences/questions/rubrics/flags under an existing document row."""
    if P.meta.get("weekly_lessons") or P.meta.get("teaching_weeks"):
        con.execute("UPDATE curriculum_document SET weekly_lessons=COALESCE(?,weekly_lessons), teaching_weeks=COALESCE(?,teaching_weeks) WHERE id=?",
                    (P.meta.get("weekly_lessons"), P.meta.get("teaching_weeks"), doc))
    if P.meta.get("summary_sub_strands") is not None and P.meta.get("summary_sub_strands") != len(P.subs):
        reason = f"summary lists {P.meta.get('summary_sub_strands')} sub-strands but detail extraction found {len(P.subs)}"
        con.execute("UPDATE curriculum_document SET needs_review=1, review_reasons=? WHERE id=?", (db.j([reason]), doc))
        P.flags.append(("error", "summary_detail_mismatch", reason, None, None))
    strand_ids = {}
    for no, name in P.strands.items():
        strand_ids[no] = con.execute("INSERT INTO strand(doc_id,number,name) VALUES(?,?,?)", (doc, no, name)).lastrowid
    sub_ids = {}
    for s in P.subs:
        app = s.get("appendix") or {}
        n = s["notes"]
        sid = con.execute("""INSERT INTO sub_strand(doc_id,strand_id,code,name,raw_name,suggested_lessons,allocated_lessons,lessons_source,pdf_page_start,pdf_page_end,
            printed_page_start,competencies,values_,pcis,links,assessment_methods,resources,non_formal) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (doc, strand_ids.get(s["strand_no"]), s["code"], s["name"], s["raw_name"], s["lessons"], None, None, s["page_start"], s["page_end"],
                           s["printed_start"], db.j(n["competencies"]), db.j(n["values"]), db.j(n["pcis"]), db.j(n["links"]),
                           app.get("methods"), app.get("resources"), app.get("nonformal"))).lastrowid
        sub_ids[s["code"]] = sid
        for x in s["slos"]:
            con.execute("INSERT INTO slo(sub_strand_id,letter,text,raw_text,kind,pdf_page) VALUES(?,?,?,?,?,?)", (sid, x["letter"], x["text"], x["raw"], x["kind"], s["page_start"]))
        for i, x in enumerate(s["exps"], 1):
            con.execute("INSERT INTO experience(sub_strand_id,idx,text,raw_text) VALUES(?,?,?,?)", (sid, i, x["text"], x["raw"]))
        for i, q in enumerate(s["kiqs"], 1):
            con.execute("INSERT INTO kiq(sub_strand_id,idx,text) VALUES(?,?,?)", (sid, i, q))
    # rubrics -> sub-strand groups
    codes = [s["code"] for s in P.subs]
    prev = -1
    for r in P.rubrics:
        end = codes.index(r["after"]) if r["after"] in codes else len(codes) - 1
        r["_end"] = end
    for r in P.rubrics:
        con.execute("INSERT INTO rubric_row(doc_id,strand_id,after_sub_strand_id,indicator,exceeds,meets,approaches,below,pdf_page) VALUES(?,?,?,?,?,?,?,?,?)",
                    (doc, None, sub_ids.get(r["after"]), r["indicator"], r["exceeds"], r["meets"], r["approaches"], r["below"], r["page"]))
    for sev, code, msg, page, sub in P.flags:
        con.execute("INSERT INTO review_flag(doc_id,sub_strand_id,severity,code,message,pdf_page) VALUES(?,?,?,?,?,?)", (doc, sub_ids.get(sub), sev, code, msg, page))
    con.commit()
    return sub_ids


def render_report(r):
    L = [f"# Curriculum ingestion report", f"Source: `{r['source']}`", ""]
    t = r["totals"]
    L += [f"- Documents ingested: **{t['documents_ingested']}**", f"- Skipped / problem files: **{t['skipped_or_problem']}**",
          f"- Sub-strands: **{t['sub_strands']}**", f"- Official suggested lessons (sum): **{t['official_lessons']}**", ""]
    L.append("## Ingested documents")
    L.append("| File | Grade | Learning area | Version | Pages | Sub-strands | Lessons | Errors | Warnings | Status |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for d in r["documents"]:
        f = d.get("flags", {})
        L.append(f"| {d['member']} | {d.get('grade','')} | {d.get('learning_area','')} | {d.get('version','')} | {d.get('pages','')} | {d.get('sub_strands','')} | {d.get('official_lessons','')} | {f.get('error','')} | {f.get('warning','')} | {d['status']} |")
    if r["skipped"]:
        L += ["", "## Skipped or problem files"]
        for d in r["skipped"]: L.append(f"- `{d['member']}` – {d['status']}: {'; '.join(d['issues'])}")
    if r["extraction_problems"]:
        L += ["", "## Archive problems"] + [f"- {p}" for p in r["extraction_problems"]]
    return "\n".join(L) + "\n"
