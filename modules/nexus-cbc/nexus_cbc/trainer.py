"""Curriculum update management and TRAIN MODEL.

UPDATE   - upload a replacement design (PDF) or a ZIP of designs; every file is validated and mapped to a grade + learning area; the user
           confirms; each becomes a NEW inactive version (the previous version is never touched).
TRAIN    - runs the real knowledge-refresh pipeline for ONE design: validate -> extract -> structure -> teachable units -> QA -> index -> activate.
           Nothing is activated unless every mandatory check passes. Previous versions are kept and can be restored.
"""
import hashlib, json, os, re, shutil, tempfile, threading, traceback, zipfile
from . import db, curriculum, ingest, units as U, providers, service, allocation, termcal

STAGES = ["Uploaded", "Validating", "Extracting curriculum", "Structuring curriculum data", "Generating teachable units", "Validating teachable units",
          "Updating knowledge indexes", "Activating curriculum", "Completed"]
_LOCK = threading.Lock()


# ---------------------------------------------------------------- UPDATE: analyse -> confirm
def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""): h.update(ch)
    return h.hexdigest()


def _quick_meta(path, name):
    """Cheap validation + cover reading (text layer only; scanned designs fall back to the file name or the user's choice)."""
    import pdfplumber
    from .learn import engine
    try:
        with pdfplumber.open(path) as pdf:
            n = len(pdf.pages); txt = "\n".join((pdf.pages[i].extract_text() or "") for i in range(min(3, n)))
    except Exception as e:
        return {"valid": False, "problem": "not a readable PDF: " + str(e)[:80]}
    if n < 1: return {"valid": False, "problem": "PDF has no pages"}
    m = engine.cover_meta({"title_text": txt, "pages": n}, name, n, path)
    return {"valid": True, "pages": n, "grade": m.get("grade"), "learning_area": m.get("learning_area"), "version": m.get("version"), "scanned": len(txt.strip()) < 40}


def analyze_upload(con, src_path, filename, staging_root, target_doc_id=None):
    """Validate an uploaded PDF/ZIP and report, per design, what it would replace. Changes nothing in the curriculum."""
    token = hashlib.sha256((filename + db.now() + os.urandom(8).hex()).encode()).hexdigest()[:20]
    stage = os.path.join(staging_root, token); os.makedirs(stage, exist_ok=True)
    problems = []
    if zipfile.is_zipfile(src_path): files = ingest.safe_extract(src_path, os.path.join(stage, "x"), log=problems)
    elif filename.lower().endswith(".pdf"):
        os.makedirs(os.path.join(stage, "x"), exist_ok=True); dst = os.path.join(stage, "x", re.sub(r"[^A-Za-z0-9._ -]", "_", filename)); shutil.copyfile(src_path, dst); files = [(filename, dst)]
    else: raise ValueError("upload a PDF or a ZIP of PDF curriculum designs")
    target = None
    if target_doc_id:
        t = con.execute("SELECT * FROM curriculum_document WHERE id=?", (int(target_doc_id),)).fetchone()
        if not t: raise LookupError("unknown curriculum design")
        target = dict(t)
    items = []
    for member, path in sorted(files):
        it = {"index": len(items), "member": member, "path": path, "status": None, "warnings": []}
        if not path.lower().endswith(".pdf"): it.update(status="skipped", warnings=["not a PDF"]); items.append(it); continue
        q = _quick_meta(path, os.path.basename(member))
        if not q["valid"]: it.update(status="invalid", warnings=[q["problem"]]); items.append(it); continue
        sha = _sha(path); it.update(sha=sha, pages=q["pages"], detected={"grade": q["grade"], "learning_area": q["learning_area"], "version": q["version"]}, scanned=q["scanned"])
        grade, area = q["grade"], q["learning_area"]
        if target:                                                         # UPDATE clicked on a row: the file must be for that grade + learning area
            if grade and str(grade) != str(target["grade"]) or area and area.lower() != (target["learning_area"] or "").lower():
                it.update(status="mismatch", warnings=[f"This file looks like Grade {grade} {area}, but you are updating Grade {target['grade']} {target['learning_area']}. Nothing will be replaced."])
                items.append(it); continue
            grade, area = target["grade"], target["learning_area"]
            if not q["grade"] or not q["learning_area"]: it["warnings"].append("Grade/learning area could not be read from the file; mapped to the design you are updating.")
        if not grade or not area: it.update(status="unmapped", warnings=["Grade or learning area could not be identified - choose them before confirming."]); items.append(it); continue
        it["target"] = {"grade": str(grade), "learning_area": area}
        same = con.execute("SELECT id,version_no FROM curriculum_document WHERE sha256=?", (sha,)).fetchone()
        act = con.execute("SELECT * FROM curriculum_document WHERE grade=? AND lower(learning_area)=lower(?) AND is_active=1", (str(grade), area)).fetchone()
        top = con.execute("SELECT MAX(version_no) v FROM curriculum_document WHERE grade=? AND lower(learning_area)=lower(?)", (str(grade), area)).fetchone()["v"] or 0
        if same: it.update(status="identical", warnings=[f"This exact file is already registered (version {same['version_no']}); it is not a new version."])
        elif act:
            it.update(status="new_version", existing={"id": act["id"], "version_no": act["version_no"], "curriculum_version": act["curriculum_version"], "file_name": act["file_name"], "uploaded_at": act["uploaded_at"] or act["ingested_at"]},
                      proposed={"version_no": top + 1, "curriculum_version": q["version"], "file_name": os.path.basename(member), "pages": q["pages"]})
            if q["version"] and q["version"] == act["curriculum_version"]: it["warnings"].append("Same version label as the current design but a different file - treat as a corrected/revised copy.")
            if q["pages"] and act["pages"] and abs(q["pages"] - act["pages"]) > 0.5 * act["pages"]: it["warnings"].append(f"Page count differs a lot ({act['pages']} -> {q['pages']}): check this is the right document.")
        else:
            it.update(status="new_design", proposed={"version_no": top + 1, "curriculum_version": q["version"], "file_name": os.path.basename(member), "pages": q["pages"]})
        items.append(it)
    json.dump({"token": token, "items": items, "problems": problems, "target": target and target["id"]}, open(os.path.join(stage, "analysis.json"), "w"))
    return {"token": token, "items": [{k: v for k, v in i.items() if k != "path"} for i in items], "extraction_problems": problems}


def confirm_upload(con, token, selections, who, store_dir, staging_root):
    """selections: [{"index": n, "grade": "7", "learning_area": "Mathematics"}] - only these files are stored; each becomes an INACTIVE new version."""
    f = os.path.join(staging_root, re.sub(r"[^a-f0-9]", "", token), "analysis.json")
    if not os.path.exists(f): raise LookupError("upload session expired - upload the file again")
    A = json.load(open(f)); out = []
    for sel in selections:
        it = next((i for i in A["items"] if i["index"] == int(sel["index"])), None)
        if not it or it["status"] in ("invalid", "skipped", "identical", "mismatch"): raise ValueError(f"file {sel.get('index')} cannot be stored ({it and it['status']})")
        grade = str(sel.get("grade") or (it.get("target") or {}).get("grade") or ""); area = sel.get("learning_area") or (it.get("target") or {}).get("learning_area") or ""
        if not grade or not area: raise ValueError("choose the grade and learning area for every file")
        if A.get("target"):
            t = con.execute("SELECT grade,learning_area FROM curriculum_document WHERE id=?", (A["target"],)).fetchone()
            if str(t["grade"]) != grade or t["learning_area"].lower() != area.lower(): raise ValueError("this upload was started for a different grade/learning area")
        fam = db._fam(grade, area); top = con.execute("SELECT MAX(version_no) v FROM curriculum_document WHERE family_key=?", (fam,)).fetchone()["v"] or 0
        act = con.execute("SELECT id FROM curriculum_document WHERE family_key=? AND is_active=1", (fam,)).fetchone()
        dest = os.path.join(store_dir, fam.replace("|", "_").replace(" ", "-")[:60]); os.makedirs(dest, exist_ok=True)
        fp = os.path.join(dest, it["sha"][:16] + ".pdf"); shutil.copyfile(it["path"], fp)
        try:
            did = con.execute("""INSERT INTO curriculum_document(file_name,zip_member,sha256,grade,learning_area,curriculum_version,pages,status,issues,ingested_at,family_key,version_no,
                is_active,file_path,uploaded_by,uploaded_at,train_status,supersedes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?)""",
                (os.path.basename(it["member"]), it["member"], it["sha"], grade, area, (it.get("detected") or {}).get("version"), it["pages"], "uploaded", "[]", db.now(), fam, top + 1,
                 fp, who, db.now(), "uploaded", act["id"] if act else None)).lastrowid
        except Exception as e:
            raise ValueError("this file is already registered") from e
        out.append({"doc_id": did, "grade": grade, "learning_area": area, "version_no": top + 1})
    con.commit(); return out


# ---------------------------------------------------------------- TRAIN MODEL
class TrainingBusy(ValueError): pass


def _same_area(detected, registered):
    """Learning-area names read from covers are noisy: only a clear contradiction (no shared word of 3+ letters) counts as a mismatch."""
    tok = lambda x: {w for w in re.findall(r"[a-z]{3,}", (x or "").lower())}
    a, b = tok(detected), tok(registered)
    return not a or not b or bool(a & b) or not any(len(w) >= 4 for w in a)


def _set(con, jid, **kw):
    sets = ", ".join(f"{k}=?" for k in kw); con.execute(f"UPDATE train_job SET {sets} WHERE id=?", (*[db.j(v) if isinstance(v, (dict, list)) else v for v in kw.values()], jid)); con.commit()


def _allocate_missing_from_source(con, d, P, who):
    """Use only a weekly figure explicitly read from the design or configured by an administrator."""
    weekly = (P.meta.get("weekly_lessons") if P is not None else None) or d.get("weekly_lessons")
    if weekly is None:
        try: weekly = allocation.resolve(con, "*", d["grade"], d["learning_area"])["lessons_per_week"]
        except allocation.AllocationMissing: return {}
    weeks = (P.meta.get("teaching_weeks") if P is not None else None) or d.get("teaching_weeks")
    if weeks is None:
        weeks = sum(int(x["weeks"]) for x in termcal.effective(con, "__curriculum__", 2026, refresh=False).values())
    con.execute("UPDATE curriculum_document SET weekly_lessons=?,teaching_weeks=? WHERE id=?", (int(weekly), int(weeks), d["id"]))
    out = allocation.allocate_sub_strands(con, d["id"], weekly, weeks, who, "school_allocation")
    if out: con.commit()
    return out


def start_training(con, doc_id, who):
    """Create the job (refuses a second concurrent job for the same design)."""
    with _LOCK:
        d = con.execute("SELECT id FROM curriculum_document WHERE id=?", (doc_id,)).fetchone()
        if not d: raise LookupError("unknown curriculum design")
        busy = con.execute("SELECT id FROM train_job WHERE doc_id=? AND status IN ('queued','running')", (doc_id,)).fetchone()
        if busy: raise TrainingBusy(f"training is already running for this design (job {busy['id']})")
        jid = con.execute("INSERT INTO train_job(doc_id,status,stage,stage_no,stages,stats,log,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                          (doc_id, "queued", STAGES[0], 0, db.j(STAGES), "{}", "[]", who, db.now())).lastrowid
        con.commit(); return jid


def run_training(db_path, jid, reviewed_dir="data/reviewed", reparse=True, provider=None):
    con = db.connect(db_path); log = []; stats = {"documents_processed": 1, "strands": 0, "sub_strands": 0, "official_lessons": 0, "teachable_units": 0, "validation_errors": 0, "warnings": 0}
    job = con.execute("SELECT * FROM train_job WHERE id=?", (jid,)).fetchone(); doc_id = job["doc_id"]
    def say(msg): log.append(f"{db.now()[11:19]} {msg}"); _set(con, jid, log=log)
    def stage(n): _set(con, jid, status="running", stage=STAGES[n], stage_no=n, stats=stats); say(f"== {STAGES[n]}")
    try:
        d = dict(con.execute("SELECT * FROM curriculum_document WHERE id=?", (doc_id,)).fetchone())
        con.execute("UPDATE curriculum_document SET train_status='training' WHERE id=?", (doc_id,)); con.commit()
        # 1 validating
        stage(1)
        fp = d.get("file_path"); has_struct = con.execute("SELECT COUNT(*) FROM sub_strand WHERE doc_id=?", (doc_id,)).fetchone()[0] > 0
        if fp:
            if not os.path.exists(fp): raise RuntimeError("the stored curriculum file is missing")
            if _sha(fp) != d["sha256"]: raise RuntimeError("the stored file does not match its recorded checksum (corrupted)")
            say(f"file verified ({d['pages']} pages, sha {d['sha256'][:12]})")
        elif not has_struct: raise RuntimeError("no stored file and no structured data to train from")
        else: say("source file was not stored for this record: re-validating and re-indexing the stored structure")
        # 2 extracting
        stage(2); P = None
        if fp and (reparse or not has_struct):
            from .learn import engine
            P = engine.parse_any(fp, d["file_name"])
            if not P.subs: raise RuntimeError("no curriculum tables could be recognised in this document (scanned image or unfamiliar layout?) - teach the engine this layout, then retry")
            say(f"parsed with '{P.meta.get('parser')}' (confidence {P.meta.get('confidence')}): {len(P.subs)} sub-strands")
            g, a = P.meta.get("grade"), P.meta.get("learning_area")
            if (g and str(g) != str(d["grade"])) or not _same_area(a, d["learning_area"]):
                raise RuntimeError(f"document content says Grade {g} {a} but it is registered as Grade {d['grade']} {d['learning_area']}: wrong file for this design")
        # 3 structuring
        stage(3)
        if P is not None:
            for t in ("rubric_row", "review_flag", "strand"): con.execute(f"DELETE FROM {t} WHERE doc_id=?", (doc_id,))
            con.execute("DELETE FROM sub_strand WHERE doc_id=?", (doc_id,)); con.commit()
            ingest.load_structure(con, doc_id, P)
            con.execute("UPDATE curriculum_document SET status='extracted', curriculum_version=COALESCE(?,curriculum_version), pages=COALESCE(?,pages) WHERE id=?", (P.meta.get("version"), P.meta.get("pages"), doc_id)); con.commit()
        subs = curriculum.sub_strands(con, doc_id)
        stats["strands"] = con.execute("SELECT COUNT(*) FROM strand WHERE doc_id=?", (doc_id,)).fetchone()[0]; stats["sub_strands"] = len(subs)
        allocated = _allocate_missing_from_source(con, d, P, job["created_by"])
        if allocated:
            say(f"allocated {sum(allocated.values())} annual lessons across {len(allocated)} sub-strands; {service.LESSONS_NOTE if hasattr(service, 'LESSONS_NOTE') else 'Lessons allocated by the school (not stated in the KICD design)'}")
            subs = curriculum.sub_strands(con, doc_id)
        stats["official_lessons"] = sum(c.get("official_lessons") or 0 for c in subs)
        stats["allocated_lessons"] = sum(c.get("allocated_lessons") or 0 for c in subs)
        fl = con.execute("SELECT severity,COUNT(*) n FROM review_flag WHERE doc_id=? AND resolved=0 GROUP BY severity", (doc_id,)).fetchall()
        stats["warnings"] = sum(r["n"] for r in fl if r["severity"] == "warning"); parse_err = sum(r["n"] for r in fl if r["severity"] == "error")
        say(f"{stats['strands']} strands, {stats['sub_strands']} sub-strands, {stats['official_lessons']} official lessons")
        missing = [c for c in subs if not c["lessons"]]
        if missing:
            _set(con, jid, status="needs_input", error=f"{len(missing)} sub-strand(s) have no KICD lesson count and no explicit weekly school allocation was available; enter the timetable allocation, then retry TRAIN.", stats=stats, finished_at=db.now())
            con.execute("UPDATE curriculum_document SET train_status='needs_input' WHERE id=?", (doc_id,)); con.commit(); say("stopped: lesson counts missing"); return jid
        # 4 units
        stage(4)
        prov = provider or providers.unit_provider(reviewed_dir)
        rep = service.generate_units(con, doc_id, prov, replace=False, fallback=U.HeuristicProvider())
        fails = [r for r in rep if r.get("validation") == "FAIL"]
        stats["teachable_units"] = con.execute("SELECT COUNT(*) FROM teachable_unit t JOIN sub_strand s ON s.id=t.sub_strand_id WHERE s.doc_id=?", (doc_id,)).fetchone()[0]
        say(f"{stats['teachable_units']} teachable units")
        # 5 QA
        stage(5); errs, warns = qa(con, doc_id, d)
        stats["validation_errors"] = len(errs) + len(fails) + parse_err; stats["warnings"] += len(warns)
        for e in errs + [f"unit generation failed for {r['code']}: {'; '.join(r['problems'])}" for r in fails]: say("ERROR " + e)
        for w in warns[:30]: say("warning " + w)
        if errs or fails or parse_err:
            raise RuntimeError(f"validation failed ({stats['validation_errors']} error(s)); the curriculum was NOT activated. See the processing report.")
        # 6 index
        stage(6); n = curriculum.index_document(con, doc_id); say(f"index rows written: {n}")
        # 7 activate
        stage(7)
        with _LOCK:
            old = con.execute("SELECT id FROM curriculum_document WHERE family_key=? AND is_active=1 AND id<>?", (d["family_key"], doc_id)).fetchone()
            ch = curriculum.diff_versions(con, old["id"], doc_id) if old else None
            if old: con.execute("UPDATE curriculum_document SET is_active=0 WHERE id=?", (old["id"],))
            con.execute("UPDATE curriculum_document SET is_active=1, train_status='TRAINED/INDEXED', trained_at=?, status='active', changes=?, supersedes=COALESCE(?,supersedes) WHERE id=?",
                        (db.now(), db.j(ch) if ch else None, old["id"] if old else None, doc_id)); con.commit()
        con.execute("DELETE FROM retrieval_cache WHERE family=?", (d["family_key"],)); con.commit()
        say("activated; previous version kept" if old else "activated")
        stage(8); _set(con, jid, status="completed", stage=STAGES[8], stage_no=8, stats=stats, finished_at=db.now()); say("TRAINING COMPLETED")
    except Exception as e:
        say("FAILED: " + str(e)[:300])
        _set(con, jid, status="failed", error=str(e)[:500], stats=stats, finished_at=db.now())
        con.execute("UPDATE curriculum_document SET train_status='failed' WHERE id=? AND train_status<>'TRAINED/INDEXED'", (doc_id,)); con.commit()
    finally:
        con.close()
    return jid


def qa(con, doc_id, d=None):
    """Stage-4 quality assurance. -> (errors, warnings)"""
    errs, warns = [], []
    d = d or dict(con.execute("SELECT * FROM curriculum_document WHERE id=?", (doc_id,)).fetchone())
    if not d.get("grade") or not d.get("learning_area"): errs.append("grade or learning area missing")
    if d.get("needs_review"):
        errs.extend(db.unj(d.get("review_reasons")) or ["design is marked needs_review"])
    subs = curriculum.sub_strands(con, doc_id)
    if not subs: errs.append("no sub-strands")
    codes = [c["code"] for c in subs]
    if len(set(codes)) != len(codes): errs.append("duplicate sub-strand codes")
    for c in subs:
        tag = f"{c['code']} {c['name']}"
        if not c["strand_name"]: warns.append(f"{tag}: strand not named")
        if not c["lessons"]: errs.append(f"{tag}: no official or allocated lesson count")
        if not (c.get("name") or "").strip() or len(c.get("name") or "") > 180: errs.append(f"{tag}: empty or over-long sub-strand name")
        if re.search(r"\d+\.\d+", c.get("name") or ""): errs.append(f"{tag}: code text remains in sub-strand name")
        if not c["slos"]: errs.append(f"{tag}: no specific learning outcomes")
        if not c["exps"]: warns.append(f"{tag}: no suggested learning experiences")
        us = curriculum.units(con, c["id"])
        if c["lessons"] and len(us) != c["lessons"]: errs.append(f"{tag}: {len(us)} teachable units but {c['lessons']} official lessons")
        if [u["seq"] for u in us] != list(range(1, len(us) + 1)): errs.append(f"{tag}: unit sequence is not 1..n")
        titles = [u["title"].strip().lower() for u in us]
        if len(set(titles)) != len(titles): errs.append(f"{tag}: duplicate teachable-unit titles")
        if us:
            ids = ",".join(str(u["id"]) for u in us)
            cs = {r[0] for r in con.execute(f"SELECT slo_id FROM unit_slo WHERE unit_id IN ({ids})")}; ce = {r[0] for r in con.execute(f"SELECT experience_id FROM unit_experience WHERE unit_id IN ({ids})")}
            ms = [x["letter"] for x in c["slos"] if x["id"] not in cs]; me = [x["idx"] for x in c["exps"] if x["id"] not in ce]
            if ms: warns.append(f"{tag}: outcomes not covered by any unit: {','.join(ms)}")
            if me: warns.append(f"{tag}: experiences not covered: {','.join(map(str, me))}")
        for u in us:
            if service.FORBIDDEN.search(u["title"] + json.dumps(u["detail"] or {})): errs.append(f"{tag}: unrelated/artefact text in unit {u['seq']}")
        for k in ("name",):
            if service.FORBIDDEN.search(c[k] or ""): errs.append(f"{tag}: PDF artefact text in the {k}")
    return errs, warns


def run_async(db_path, jid, **kw):
    t = threading.Thread(target=run_training, args=(db_path, jid), kwargs=kw, daemon=True); t.start(); return t


def job_status(con, jid):
    r = con.execute("SELECT * FROM train_job WHERE id=?", (jid,)).fetchone()
    if not r: raise LookupError("unknown job")
    d = dict(r)
    for k in ("stages", "stats", "log"): d[k] = db.unj(d[k])
    return d


# ---------------------------------------------------------------- versions
def restore_version(con, doc_id, who):
    d = con.execute("SELECT * FROM curriculum_document WHERE id=?", (doc_id,)).fetchone()
    if not d: raise LookupError("unknown curriculum design")
    if d["train_status"] not in ("TRAINED/INDEXED", "legacy", "extracted") and not d["trained_at"]: raise ValueError("only a version that was successfully trained can be restored")
    if con.execute("SELECT COUNT(*) FROM teachable_unit t JOIN sub_strand s ON s.id=t.sub_strand_id WHERE s.doc_id=?", (doc_id,)).fetchone()[0] == 0: raise ValueError("this version has no teachable units; train it first")
    with _LOCK:
        con.execute("UPDATE curriculum_document SET is_active=0 WHERE family_key=? AND id<>?", (d["family_key"], doc_id)); con.execute("UPDATE curriculum_document SET is_active=1 WHERE id=?", (doc_id,))
        con.execute("DELETE FROM retrieval_cache WHERE family=?", (d["family_key"],)); con.commit()
    curriculum.index_document(con, doc_id)
    return {"restored": doc_id, "version_no": d["version_no"]}


def affected_documents(con, doc_id):
    """Professional records generated from an OLDER version of this design (they keep their version reference; they are not rewritten)."""
    d = con.execute("SELECT family_key FROM curriculum_document WHERE id=?", (doc_id,)).fetchone()
    old = {r["id"] for r in con.execute("SELECT id FROM curriculum_document WHERE family_key=? AND id<>?", (d["family_key"], doc_id))}
    out = []
    for r in con.execute("SELECT id,kind,title,status,owner,school_id,content FROM document WHERE kind IN ('scheme','lesson_plan','assignment','assessment','journal','records')"):
        m = (db.unj(r["content"]) or {}).get("meta") or {}
        if m.get("curriculum_doc_id") in old: out.append({"id": r["id"], "kind": r["kind"], "title": r["title"], "status": r["status"], "owner": r["owner"], "school_id": r["school_id"], "curriculum_doc_id": m["curriculum_doc_id"]})
    return out


def refresh_all(con, who, db_path, full=False, reviewed_dir="data/reviewed", synchronous=False):
    """Incremental by default: only designs that are not indexed at the current index version. full=True re-validates and re-indexes everything active."""
    q = "SELECT id FROM curriculum_document WHERE is_active=1" + ("" if full else " AND COALESCE(index_version,0)<?")
    rows = con.execute(q, () if full else (db.INDEX_VERSION,)).fetchall(); jobs = []
    for r in rows:
        try: jobs.append(start_training(con, r["id"], who))
        except TrainingBusy: continue
    def work():
        for j in jobs: run_training(db_path, j, reviewed_dir=reviewed_dir, reparse=False)
    if synchronous: work()
    else: threading.Thread(target=work, daemon=True).start()
    return jobs
