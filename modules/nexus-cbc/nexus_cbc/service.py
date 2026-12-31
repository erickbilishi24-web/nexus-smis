"""Workflow service: the layer NEXUS SMIS screens/APIs call. Handles generation, validation, drafts, edits,
explicit approval, version history, export. School isolation and ownership are enforced here."""
import os, re, json, subprocess, shutil
from . import db, curriculum, units as U, content as K, schedule, config, allocation, papers, termcal
from .render import scheme as R_scheme, lessonplan as R_lp, others as R_other, papers_doc as R_paper

DRAFT = "DRAFT – AWAITING TEACHER REVIEW"
LESSONS_NOTE = "Lessons allocated by the school (not stated in the KICD design)"
FORBIDDEN = re.compile(r"(Property of the Government|Not for Sale|Page\s*\||https?://|www\.)", re.I)


class PermissionDenied(Exception): pass


class User:
    def __init__(self, user_id, school_id, role="teacher", name=""):
        self.id, self.school_id, self.role, self.name = user_id, school_id, role, name   # role: teacher | admin | curriculum_admin


# ---------------------------------------------------------------- curriculum / units
def generate_units(con, doc_id, provider, replace=False, fallback=None):
    """Generate -> validate -> store (once). Returns coverage report per sub-strand."""
    report = []
    for ctx in curriculum.sub_strands(con, doc_id):
        try:
            if not ctx["lessons"]: raise ValueError("this design gives no lesson count for the sub-strand: set it first (set_lessons / distribute_lessons) - it is never guessed")
            us = provider.generate(ctx)
            gen, conf = provider.name, provider.confidence
            if U.validate_units(ctx, us): raise ValueError("; ".join(U.validate_units(ctx, us)))
        except Exception as e:
            if fallback is None:
                report.append({"code": ctx["code"], "name": ctx["name"], "validation": "FAIL", "problems": [str(e)[:200]], "stored": False}); continue
            us = fallback.generate(ctx); gen, conf = fallback.name + " (fallback: " + str(e)[:60] + ")", fallback.confidence
        stored = U.store(con, ctx, us, gen, conf, replace=replace)
        cov = U.coverage(ctx, us); cov.update(code=ctx["code"], name=ctx["name"], stored=stored, generator=gen, confidence=conf)
        report.append(cov)
    return report


def _lesson_flag(con, doc_id, sub_id, who, msg):
    con.execute("INSERT INTO review_flag(doc_id,sub_strand_id,severity,code,message,pdf_page) VALUES(?,?,?,?,?,NULL)", (doc_id, sub_id, "info", "lessons_set_by_user", msg))


def set_lessons(con, sub_strand_id, n, who="admin"):
    """Set a school allocation for a design that has no KICD per-sub-strand count."""
    n = int(n)
    if not 1 <= n <= 60: raise ValueError("lessons must be 1-60")
    r = con.execute("SELECT doc_id FROM sub_strand WHERE id=?", (sub_strand_id,)).fetchone()
    if r is None: raise ValueError("unknown sub-strand")
    con.execute("UPDATE sub_strand SET allocated_lessons=?, lessons_source='school_allocation' WHERE id=?", (n, sub_strand_id))
    msg = f"Lesson allocation {n} set by {who}; the design itself states none"
    _lesson_flag(con, r["doc_id"], sub_strand_id, who, msg)
    con.execute("INSERT INTO curriculum_change_log(doc_id,action,actor,detail,created_at) VALUES(?,?,?,?,?)", (r["doc_id"], "lesson_allocation_edit", who, db.j({"sub_strand_id": sub_strand_id, "allocated_lessons": n}), db.now()))
    con.commit(); return n


def distribute_lessons(con, doc_id, total, who="admin"):
    """Spread the lessons available in the year (e.g. 3 terms x 13 weeks x lessons per week) over sub-strands that have no stated count,
    in proportion to how much each one asks of the learner (outcomes + experiences). Counts the design states are left alone."""
    subs = [c for c in curriculum.sub_strands(con, doc_id)]
    fixed = sum((c["official_lessons"] if c["official_lessons"] is not None else c.get("allocated_lessons")) or 0 for c in subs)
    open_ = [c for c in subs if c["official_lessons"] is None and not c.get("allocated_lessons")]
    left = int(total) - fixed
    if not open_: return {}
    if left < len(open_): raise ValueError("not enough lessons for the sub-strands without a stated count")
    w = [max(1, len(c["slos"]) + len(c["exps"])) for c in open_]; tot = sum(w)
    share = [max(1, int(left * x / tot)) for x in w]
    while sum(share) < left: i = max(range(len(w)), key=lambda i: left * w[i] / tot - share[i]); share[i] += 1
    while sum(share) > left: i = max((i for i in range(len(w)) if share[i] > 1), key=lambda i: share[i] - left * w[i] / tot); share[i] -= 1
    out = {}
    for c, n in zip(open_, share):
        con.execute("UPDATE sub_strand SET allocated_lessons=?, lessons_source='school_allocation' WHERE id=?", (n, c["id"]))
        _lesson_flag(con, doc_id, c["id"], who, f"Lesson allocation {n} allocated by {who} from {total} available lessons (the design states none) - review")
        con.execute("INSERT INTO curriculum_change_log(doc_id,action,actor,detail,created_at) VALUES(?,?,?,?,?)", (doc_id, "lesson_allocation_edit", who, db.j({"sub_strand_id": c["id"], "allocated_lessons": n}), db.now())); out[c["id"]] = n
    con.commit(); return out


def coverage_report_md(report, grade, area):
    L = [f"# Teachable-unit coverage report – Grade {grade} {area}", "",
         "| Sub-strand | Official lessons | Units | Allocated | SLO covered | Experiences covered | Missing | Generator | Status |", "|---|---|---|---|---|---|---|---|---|"]
    tl = tu = 0
    for r in report:
        if "official_lessons" not in r:
            L.append(f"| {r['code']} {r['name']} | – | – | – | – | – | {'; '.join(r['problems'])} | – | FAIL |"); continue
        tl += r["official_lessons"]; tu += r["generated_units"]
        miss = []
        if r["slo_missing"]: miss.append("SLO " + ",".join(r["slo_missing"]))
        if r["experience_missing"]: miss.append("Exp " + ",".join(map(str, r["experience_missing"])))
        L.append(f"| {r['code']} {r['name']} | {r['official_lessons']} | {r['generated_units']} | {r['allocated_lessons']} | {r['slo_covered']}/{r['slo_total']} | {r['experience_covered']}/{r['experience_total']} | {', '.join(miss) or '–'} | {r['generator'][:28]} | {r['validation']} |")
    L += ["", f"**Total official suggested lessons: {tl}. Total generated teachable units: {tu}.**",
          "Units are DRAFT until an authorised curriculum reviewer approves them. Experience-to-outcome mapping is AI-proposed, not official."]
    return "\n".join(L)


# ---------------------------------------------------------------- documents
def _save(con, user, kind, title, content, term=None, year=None, sub_strand_id=None, unit_id=None, parent_id=None):
    if isinstance(content.get("meta"), dict):          # the teacher on every professional document is the signed-in user, never typed
        content["meta"]["teacher"] = user.name or content["meta"].get("teacher") or user.id; content["meta"]["teacher_id"] = user.id
    cur = con.execute("""INSERT INTO document(school_id,kind,owner,year,term,sub_strand_id,unit_id,parent_id,title,status,version,content,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,1,?,?,?)""", (user.school_id, kind, user.id, year, term, sub_strand_id, unit_id, parent_id, title, DRAFT, db.j(content), db.now(), db.now()))
    did = cur.lastrowid
    con.execute("INSERT INTO document_history(document_id,version,action,actor,content,ts) VALUES(?,?,?,?,?,?)", (did, 1, "generated", user.id, db.j(content), db.now()))
    con.commit()
    return did


def _repair_generated_content(content):
    """Remove obsolete missing-KIQ placeholders from old drafts at the read/export boundary."""
    if not isinstance(content, dict): return content
    if content.get("kind") == "scheme":
        for row in content.get("rows", []):
            if not isinstance(row, dict): continue
            kiq = str(row.get("kiq") or "")
            if "[REVIEW:" in kiq or not kiq.strip():
                title = row.get("_unit_title") or row.get("substrand") or "the lesson focus"
                focus = row.get("substrand") or title
                if row.get("_filler"):
                    row["kiq"] = "What evidence shows that learners can apply the work covered?"
                else:
                    row["kiq"] = U.inquiry_for({"title": title, "focus": focus}, {"name": row.get("strand", "")})
            if row.get("_filler") and str(row.get("substrand") or "").strip().lower() == "revision and consolidation":
                old_outcome = str(row.get("outcome") or "")
                topics = old_outcome.replace("Revision of:", "", 1).split(" through a ", 1)[0].strip(" .;:")
                row["substrand"] = f"Applied practice: {topics}" if topics else "Applied learning workshop"
                topic_list = topics or "the work covered"
                mode = R_scheme._revision_mode(row.get("wk", 1), row.get("lsn", 1))
                row["outcome"] = f"Learners connect {topic_list} through a {mode}."
                row["experience"] = f"Learners use a {mode} to connect {topic_list}, complete one application task, compare evidence with a partner, and correct one misconception."
                row["resources"] = str(row.get("resources") or "").replace("revision worksheet", "practice worksheet")
            elif row.get("_filler") and str(row.get("substrand") or "").strip().lower() == "end-of-term assessment" and str(row.get("outcome") or "").startswith("Revision of:"):
                row["outcome"] = "Learners demonstrate understanding of the work taught and explain corrections after assessment."
    if content.get("kind") == "lesson_plan" or "lesson" in content:
        lesson = content.get("lesson") or {}
        kiq = lesson.get("kiq") or []
        if not kiq or any("[REVIEW:" in str(x) for x in kiq):
            meta = content.get("meta") or {}
            lesson["kiq"] = [U.inquiry_for({"title": lesson.get("title") or meta.get("substrand", "the lesson"), "focus": meta.get("substrand") or lesson.get("title")}, {"name": meta.get("learning_area", "")})]
        if not lesson.get("resources"):
            meta = content.get("meta") or {}
            lesson["resources"] = U.resources_for({"name": meta.get("learning_area", ""), "resources": "", "area_resources": None, "exps": []}, {"title": lesson.get("title", "the lesson"), "focus": lesson.get("title", "the lesson"), "exp_idx": []})
    return content


def get_document(con, user, doc_id):
    r = con.execute("SELECT * FROM document WHERE id=?", (doc_id,)).fetchone()
    if not r or r["school_id"] != user.school_id: raise PermissionDenied("document not found in your school")
    if user.role == "teacher" and r["owner"] != user.id: raise PermissionDenied("not your document")
    d = dict(r); d["content"] = _repair_generated_content(db.unj(d["content"])); return d


def list_documents(con, user, kind=None):
    q = "SELECT id,kind,title,status,version,owner,term,year,updated_at FROM document WHERE school_id=?"; a = [user.school_id]
    if user.role == "teacher": q += " AND owner=?"; a.append(user.id)
    if kind: q += " AND kind=?"; a.append(kind)
    return [dict(r) for r in con.execute(q + " ORDER BY id DESC", a)]


def edit_document(con, user, doc_id, new_content, note="edited"):
    d = get_document(con, user, doc_id)
    if d["status"].startswith("APPROVED"): raise PermissionDenied("approved documents must be re-opened (new version) before editing")
    v = d["version"] + 1
    if isinstance(new_content.get("meta"), dict) and isinstance(d["content"].get("meta"), dict):
        for k in ("teacher", "teacher_id"):
            if k in d["content"]["meta"]: new_content["meta"][k] = d["content"]["meta"][k]
    new_content["version"] = v; new_content["status"] = DRAFT
    con.execute("UPDATE document SET content=?,version=?,status=?,updated_at=? WHERE id=?", (db.j(new_content), v, DRAFT, db.now(), doc_id))
    con.execute("INSERT INTO document_history(document_id,version,action,actor,content,ts) VALUES(?,?,?,?,?,?)", (doc_id, v, note, user.id, db.j(new_content), db.now()))
    con.commit(); return v


def approve_document(con, user, doc_id):
    """Explicit action only. Teachers approve their own; admins may approve any in their school."""
    d = get_document(con, user, doc_id)
    c = d["content"]; label = f"APPROVED by {user.name or user.id} on {db.now()[:10]}"
    c["status"] = label
    con.execute("UPDATE document SET status=?,approved_by=?,approved_at=?,content=?,updated_at=? WHERE id=?", (label, user.id, db.now(), db.j(c), db.now(), doc_id))
    con.execute("INSERT INTO document_history(document_id,version,action,actor,content,ts) VALUES(?,?,?,?,?,?)", (doc_id, d["version"], "approved", user.id, db.j(c), db.now()))
    con.commit(); return label


def history(con, user, doc_id):
    get_document(con, user, doc_id)
    return [dict(r) for r in con.execute("SELECT version,action,actor,ts FROM document_history WHERE document_id=? ORDER BY id", (doc_id,))]


def _stamp_teacher(path, name):
    """Every exported professional document shows the signed-in teacher's name in its page header."""
    if not name: return
    from docx import Document
    from docx.shared import Pt
    d = Document(path)
    for sec in d.sections:
        txt = "Teacher: " + name
        if any(txt in p.text for p in sec.header.paragraphs): continue
        p = sec.header.add_paragraph(); p.alignment = 1; r = p.add_run(txt); r.bold = True; r.font.size = Pt(9)
    d.save(path)


def _teacher_of(con, d):
    m = d["content"].get("meta") or {}
    if m.get("teacher"): return m["teacher"]
    r = con.execute("SELECT name FROM app_user WHERE school_id=? AND id=?", (d["school_id"], d["owner"])).fetchone()
    return (r["name"] if r and r["name"] else d["owner"])


def export(con, user, doc_id, out_dir, fmt="docx", layout=None, part="learner"):
    """Export is an explicit user action (never automatically). part (papers only): learner | teacher."""
    d = get_document(con, user, doc_id); c = d["content"]; kind = d["kind"]
    os.makedirs(out_dir, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 ._-]", "", d["title"]).strip() or f"doc{doc_id}"
    if kind == "lesson_plan_week":
        import zipfile
        zp = os.path.join(out_dir, safe + ".zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for i, pid in enumerate(c["plans"], 1):
                f = export(con, user, pid, out_dir, fmt, layout); z.write(f, f"{i:02d} " + os.path.basename(f)); os.remove(f)
        return zp
    if kind in ("assignment", "assessment") and c.get("scope") == "paper" and part == "teacher": safe += " - Teacher marking guide"
    path = os.path.join(out_dir, safe + ".docx")
    if kind == "scheme": R_scheme.build(c, path, layout)
    elif kind == "lesson_plan": R_lp.build(c, path, layout)
    elif kind == "notes": R_other.notes(c, path)
    elif kind == "records": R_other.records(c, path)
    elif kind in ("assignment", "assessment") and c.get("scope") == "paper": R_paper.paper(c, path, part)
    elif kind == "assessment": R_other.topic_assessment(c, path) if c.get("scope") == "topic" else R_other.assessment(c, path)
    elif kind == "progress": R_other.progress(c, path)
    elif kind == "assignment": R_other.assignment(c, path)
    elif kind == "journal": R_paper.journal_entry(c, path) if c.get("scope") == "entry" else R_other.journal(c, path)
    else: raise ValueError(kind)
    _stamp_teacher(path, _teacher_of(con, d))
    if fmt == "pdf":
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", out_dir, path], check=True, capture_output=True, timeout=180)
        os.remove(path); path = os.path.join(out_dir, safe + ".pdf")
    return path


# ---------------------------------------------------------------- generation
def _unit_links(con, u): return U.unit_links(con, u["id"])


def scheme_preview(con, school, grade, learning_area, term, weeks=None, half_term=None, lessons_per_week=None, teach_in_half_term=False, year=None):
    """Curriculum coverage and scheduling validation (shown BEFORE generating)."""
    doc = curriculum.find_document(con, grade, learning_area); curriculum.verify_context(con, doc["id"], grade, learning_area)
    allu = schedule.ordered_units(con, doc["id"])
    if not allu: raise LookupError("no teachable units stored for this curriculum - train the curriculum first")
    lpw = int(lessons_per_week or school.lessons_per_week)
    official = sum((c["lessons"] or 0) for c in curriculum.sub_strands(con, doc["id"]))
    yr = year or school.year or __import__("datetime").date.today().year
    cal = termcal.effective(con, school.school_id, yr)                       # school's own calendar, else the up-to-date Ministry calendar
    mine = cal.pop(int(term))
    if weeks is None: weeks, half_term = mine["weeks"], (half_term if half_term is not None else mine["half_term_week"])
    cov = schedule.coverage(allu, term, cal, weeks, half_term, lpw, teach_in_half_term, official)
    cov["calendar_sources"] = {t: {"origin": v["origin"], "source": v["source"], "weeks": v["weeks"]} for t, v in {**cal, int(term): mine}.items()}
    return cov, doc, allu


def generate_scheme(con, user, school, grade, learning_area, term, term_plan=None, approved_only=False, layout=None,
                    weeks=None, half_term=None, lessons_per_week=None, teach_in_half_term=False, confirm_shortfall=False, allocation_source=None):
    """With `weeks` the v0.5 calendar-aware planner is used (half-term, per-area allocation, capacity validation, surplus lessons);
    without it the original behaviour (school.term_teaching_weeks) is preserved."""
    if weeks is None:
        doc = curriculum.find_document(con, grade, learning_area); curriculum.verify_context(con, doc["id"], grade, learning_area)
        allu = schedule.ordered_units(con, doc["id"], approved_only)
        if not allu: raise LookupError("no teachable units stored for this curriculum - run generate-units first")
        placed = schedule.place(schedule.term_slice(allu, school, term, term_plan), school, term); cov = None
        for r in placed: r["links"] = _unit_links(con, r["unit"])
        rows = R_scheme.scheme_rows(placed); real = placed
    else:
        cov, doc, allu = scheme_preview(con, school, grade, learning_area, term, weeks, half_term, lessons_per_week, teach_in_half_term)
        if approved_only: allu = schedule.ordered_units(con, doc["id"], True)
        if cov["warnings"] and not confirm_shortfall: raise schedule.CoverageWarning(cov)
        lpw = cov["lessons_per_week"]; per = lpw
        tw = len(schedule.teaching_weeks(weeks, half_term, teach_in_half_term))
        start = cov["units_before_term"]; slice_ = allu[start:start + cov["units_in_term"]]
        placed_rows = schedule.place_v2(slice_, weeks, half_term, lpw, teach_in_half_term, fill_surplus=True)
        flat = [r for r in placed_rows if "ctx" in r]
        for r in flat: r["links"] = _unit_links(con, r["unit"])
        fl = [r for r in placed_rows if r.get("filler")]
        if fl: fl[-1]["last_slot"] = True
        covered = [c["name"] for c, _ in allu[:start]]
        rows = R_scheme.scheme_rows(placed_rows, covered=covered); real = flat
        if not cov["warnings"]: pass
        cov["revision_slots"] = len(fl)
    teacher = user.name or school.teacher_name
    has_allocated = any(c.get("lessons_source") == "school_allocation" for c in curriculum.sub_strands(con, doc["id"]))
    meta = {"school_name": school.school_name, "logo_path": school.logo_path, "teacher": teacher, "teacher_id": user.id, "grade": str(grade),
            "learning_area": doc["learning_area"], "term": term, "year": school.year, "class_name": school.class_name,
            "curriculum_version": doc["curriculum_version"], "curriculum_version_no": doc.get("version_no"), "curriculum_document": doc["file_name"], "curriculum_doc_id": doc["id"]}
    if cov: meta.update(weeks=int(weeks), half_term_week=half_term, lessons_per_week=cov["lessons_per_week"], allocation_source=allocation_source or "entered", coverage=cov)
    if has_allocated:
        meta["lessons_note"] = LESSONS_NOTE
        for row in rows:
            row["lessons_note"] = LESSONS_NOTE
    content = {"kind": "scheme", "status": DRAFT, "version": 1, "meta": meta, "rows": rows}
    probs = validate_scheme(content, real, layout)
    if probs: raise ValueError("scheme failed validation: " + "; ".join(probs))
    return _save(con, user, "scheme", f"Scheme of Work Grade {grade} {doc['learning_area']} Term {term} {school.year}", content, term, school.year)


def validate_scheme(content, placed, layout=None):
    p = []
    cols = config.SCHEME_LAYOUTS[layout or config.DEFAULT_SCHEME_LAYOUT]
    if len(cols) != 10: p.append("scheme must have exactly ten columns")
    rows = [r for r in content["rows"] if r.get("_unit_id")]
    if len(rows) != len(placed): p.append("rows != approved teachable units placed")
    seen = set()
    for r, pl in zip(rows, placed):
        if r["_unit_id"] in seen: p.append("duplicated lesson")
        seen.add(r["_unit_id"])
        if r["strand"] != curriculum.display_label(pl["ctx"]["strand_name"]) or r["substrand"] != curriculum.display_label(pl["ctx"]["name"]): p.append("strand/sub-strand mismatch")
        if r["refl"]: p.append("Refl column must be blank")
        for k in ("strand", "substrand", "outcome", "experience", "kiq", "resources"):
            if FORBIDDEN.search(r[k]): p.append(f"forbidden text in {k}")
        if re.search(r"by the end of the sub[\s-]*strand|specific learning outcomes", r["outcome"], re.I): p.append("boilerplate in outcome")
        if re.search(r"by the end of|core competenc|pertinent", r["experience"], re.I): p.append("outcome/competency text in experiences")
        # Do not reject legitimate KICD titles such as the Essential Mathematics
        # strand named exactly “Strand”. Numeric section codes are removed by
        # curriculum.display_label(); generic words are valid source content.
        if "[REVIEW" in r["kiq"]: p.append("INFO review flag: missing inquiry question")
    return [x for x in p if not x.startswith("INFO")]


def _unit_by_ref(con, scheme_doc, week, lsn):
    for r in scheme_doc["content"]["rows"]:
        pass


def generate_lesson_plan(con, user, school, scheme_doc_id, row_index, llm=None, date="", time="", venue="", start_time="", end_time=""):
    s = get_document(con, user, scheme_doc_id)
    if s["kind"] != "scheme": raise ValueError("not a scheme")
    rows = s["content"]["rows"]
    row = rows[row_index]
    if not row.get("_unit_id"): raise ValueError("this row is a break or revision slot, not a scheduled teachable lesson")
    wk = next((r["wk"] for r in reversed(rows[:row_index + 1]) if r["wk"]), "")
    unit = next(u for u in curriculum.units(con, row["_substrand_id"]) if u["id"] == row["_unit_id"])
    ctx = curriculum.context(con, row["_substrand_id"])
    all_u = curriculum.units(con, ctx["id"])
    prev_u = next((x for x in all_u if x["seq"] == unit["seq"] - 1), None)
    next_u = next((x for x in all_u if x["seq"] == unit["seq"] + 1), None)
    links = _unit_links(con, unit)
    lesson = llm.lesson(ctx, unit, prev_u, next_u, links) if llm else K.heuristic_lesson(ctx, unit, prev_u, next_u, links)
    probs = validate_lesson(ctx, unit, lesson, links)
    if probs: raise ValueError("lesson plan failed validation: " + "; ".join(probs))
    m = {"school_name": school.school_name, "logo_path": school.logo_path, "teacher": user.name or school.teacher_name, "grade": ctx["grade"], "class_name": school.class_name,
         "learning_area": ctx["learning_area"], "term": s["term"], "year": s["year"], "week": wk, "date": "", "time": "",   # v0.5.2: date and time are left blank for the teacher to write in by hand

         "roll": school.roll, "venue": venue or school.venue, "teacher_id": user.id, "curriculum_version_no": s["content"]["meta"].get("curriculum_version_no"), "curriculum_doc_id": ctx["doc_id"], "strand": ctx["strand_name"], "substrand": ctx["name"], "unit_seq": unit["seq"], "unit_total": len(all_u),
         "curriculum_version": ctx["curriculum_version"], "curriculum_document": ctx["file_name"], "unit_id": unit["id"], "scheme_doc_id": scheme_doc_id}
    content = {"kind": "lesson_plan", "status": DRAFT, "version": 1, "meta": m, "lesson": lesson}
    return _save(con, user, "lesson_plan", f"Lesson Plan Grade {ctx['grade']} {ctx['learning_area']} {ctx['name']} Lesson {unit['seq']}", content, s["term"], s["year"], ctx["id"], unit["id"], scheme_doc_id)


def validate_lesson(ctx, unit, L, links):
    p = K.validate_lesson(L)
    if not L.get("title") or L["title"] != unit["title"]: p.append("lesson title does not match selected teachable unit")
    off = {k["text"] for k in links["kiq"]}
    # Official questions remain authoritative when stored. AI-provisional units may
    # have no stored question, so their topic-specific generated question is valid.
    if off:
        for q in L.get("kiq", []):
            if q not in off: p.append("inquiry question is not an official KICD question")
    elif not L.get("kiq"):
        p.append("lesson plan needs a key inquiry question")
    return p


def _meta_for(school, ctx, unit, all_u, s):
    return {"school_name": school.school_name, "logo_path": school.logo_path, "teacher": school.teacher_name, "grade": ctx["grade"], "learning_area": ctx["learning_area"],
            "term": s["term"], "year": s["year"], "strand": ctx["strand_name"], "substrand": ctx["name"], "unit_seq": unit["seq"], "unit_total": len(all_u)}


def _ctx_unit(con, user, scheme_doc_id, row_index):
    s = get_document(con, user, scheme_doc_id); row = s["content"]["rows"][row_index]
    if not row.get("_unit_id"): raise ValueError("this row is a break or revision slot, not a scheduled teachable lesson")
    ctx = curriculum.context(con, row["_substrand_id"]); all_u = curriculum.units(con, ctx["id"])
    unit = next(u for u in all_u if u["id"] == row["_unit_id"])
    return s, ctx, unit, all_u, _unit_links(con, unit)


def generate_notes(con, user, school, scheme_doc_id, row_index, llm_notes=None):
    s, ctx, unit, all_u, links = _ctx_unit(con, user, scheme_doc_id, row_index)
    N = llm_notes.notes(ctx, unit, links) if llm_notes else K.notes_outline(ctx, unit, links)
    c = {"kind": "notes", "status": DRAFT, "version": 1, "meta": _meta_for(school, ctx, unit, all_u, s), "notes": N}
    return _save(con, user, "notes", f"Lesson Notes {ctx['name']} Lesson {unit['seq']}", c, s["term"], s["year"], ctx["id"], unit["id"], scheme_doc_id)


def generate_assessment(con, user, school, scheme_doc_id, row_index):
    s, ctx, unit, all_u, links = _ctx_unit(con, user, scheme_doc_id, row_index)
    c = {"kind": "assessment", "status": DRAFT, "version": 1, "meta": _meta_for(school, ctx, unit, all_u, s), "unit_title": unit["title"], "assessment": K.assessment_tools(ctx, unit, links)}
    return _save(con, user, "assessment", f"Assessment Tools {ctx['name']} Lesson {unit['seq']}", c, s["term"], s["year"], ctx["id"], unit["id"], scheme_doc_id)


def generate_progress(con, user, school, scheme_doc_id, row_index):
    s, ctx, unit, all_u, links = _ctx_unit(con, user, scheme_doc_id, row_index)
    d = unit["detail"]
    c = {"kind": "progress", "status": DRAFT, "version": 1, "meta": _meta_for(school, ctx, unit, all_u, s), "unit_title": unit["title"],
         "outcome": d["outcomes"]["skill"], "activity": K.assessment_tools(ctx, unit, links)["written"][1].split(": ", 1)[1][:90], "learners": school.learners}
    return _save(con, user, "progress", f"Learner Progress {ctx['name']} Lesson {unit['seq']}", c, s["term"], s["year"], ctx["id"], unit["id"], scheme_doc_id)


def generate_records(con, user, school, scheme_doc_id):
    s = get_document(con, user, scheme_doc_id); rows = []
    for r in s["content"]["rows"]:
        if not r.get("_unit_id"): continue
        unit = con.execute("SELECT title,detail FROM teachable_unit WHERE id=?", (r["_unit_id"],)).fetchone()
        det = db.unj(unit["detail"])
        wk = r["wk"]
        rows.append({"wk": wk, "lsn": r["lsn"], "strand": r["strand"], "substrand": r["substrand"], "content": unit["title"], "reference": ", ".join((det.get("resources") or [])[:4])})
    carry = ""
    for r in rows:
        if r["wk"]: carry = r["wk"]
        else: r["wk"] = carry
    m = dict(s["content"]["meta"]); m.pop("class_name", None)
    c = {"kind": "records", "status": DRAFT, "version": 1, "meta": m, "rows": rows}
    return _save(con, user, "records", f"Records of Work Grade {m['grade']} {m['learning_area']} Term {m['term']}", c, s["term"], s["year"], None, None, scheme_doc_id)


def generate_full_set(con, user, school, scheme_doc_id, llm=None):
    """All records for every lesson in a scheme (explicit teacher action)."""
    s = get_document(con, user, scheme_doc_id); ids = {"records": generate_records(con, user, school, scheme_doc_id), "lessons": []}
    for i, row in enumerate(s["content"]["rows"]):
        if not row.get("_unit_id"): continue                       # half-term break and revision slots have no lesson plan
        ids["lessons"].append({"row": i, "lesson_plan": generate_lesson_plan(con, user, school, scheme_doc_id, i, llm),
                               "notes": generate_notes(con, user, school, scheme_doc_id, i), "assessment": generate_assessment(con, user, school, scheme_doc_id, i)})
    return ids


def regenerate_section(con, user, school, doc_id, section, llm=None):
    """Regenerate ONE section of a lesson plan (teacher keeps the rest of their edits)."""
    d = get_document(con, user, doc_id)
    if d["kind"] != "lesson_plan": raise ValueError("section regeneration is available for lesson plans")
    if d["status"].startswith("APPROVED"): raise PermissionDenied("re-open approved documents before regenerating")
    c = d["content"]; m = c["meta"]
    unit = next(u for u in curriculum.units(con, d["sub_strand_id"]) if u["id"] == d["unit_id"])
    ctx = curriculum.context(con, d["sub_strand_id"]); allu = curriculum.units(con, ctx["id"])
    prev_u = next((x for x in allu if x["seq"] == unit["seq"] - 1), None); next_u = next((x for x in allu if x["seq"] == unit["seq"] + 1), None)
    links = _unit_links(con, unit)
    fresh = llm.lesson(ctx, unit, prev_u, next_u, links) if llm else K.heuristic_lesson(ctx, unit, prev_u, next_u, links)
    if section not in ("steps", "introduction", "conclusion", "extended", "integration", "resources", "organisation"): raise ValueError("unknown section")
    c["lesson"][section] = fresh[section]
    return edit_document(con, user, doc_id, c, "regenerated " + section)


# ---------------------------------------------------------------- topic-level documents (form: grade, area, term, year, teacher, topic/strand)
def _topic_ctx(con, sub_strand_ids):
    ctxs = [curriculum.context(con, i) for i in sub_strand_ids]
    if not ctxs: raise ValueError("choose a topic / sub-strand")
    if len({(c["doc_id"]) for c in ctxs}) != 1: raise ValueError("choose sub-strands of one curriculum design")
    units = {}
    for c in ctxs:
        us = curriculum.units(con, c["id"])
        if not us: raise LookupError(f"no teachable units stored for '{c['name']}' - generate units first")
        units[c["id"]] = us
    return ctxs, units


def _meta_topic(school, ctxs, term, year, teacher=None):
    return {"school_name": school.school_name, "logo_path": school.logo_path, "teacher": teacher or school.teacher_name, "grade": ctxs[0]["grade"],
            "learning_area": ctxs[0]["learning_area"], "term": term, "year": year or school.year, "class_name": school.class_name,
            "strand": "; ".join(dict.fromkeys(c["strand_name"] or "" for c in ctxs)), "substrand": K._topic_name(ctxs),
            "curriculum_version": ctxs[0]["curriculum_version"]}


def _topic_doc(con, user, school, kind, label, fn, sub_strand_ids, term, year, teacher):
    ctxs, units = _topic_ctx(con, sub_strand_ids)
    parts = {}; rub = []
    for c in ctxs:
        links = {u["id"]: _unit_links(con, u) for u in units[c["id"]]}
        for k, v in fn(c, units[c["id"]], links).items(): parts[(f"{c['name']} - " if len(ctxs) > 1 else "") + k] = v
        rub += c.get("rubric") or []
    content = {"kind": kind, "status": DRAFT, "version": 1, "meta": _meta_topic(school, ctxs, term, year, teacher), "scope": "topic",
               "parts": parts, "rubric": rub}
    return _save(con, user, kind, f"{label} Grade {ctxs[0]['grade']} {ctxs[0]['learning_area']} {K._topic_name(ctxs)[:60]} Term {term}", content, term, year or school.year, ctxs[0]["id"])


def generate_assignment(con, user, school, sub_strand_ids, term, year=None, teacher=None):
    return _topic_doc(con, user, school, "assignment", "Assignment", K.assignment_parts, sub_strand_ids, term, year, teacher)


def generate_topic_assessment(con, user, school, sub_strand_ids, term, year=None, teacher=None):
    return _topic_doc(con, user, school, "assessment", "Assessment", K.topic_assessment_parts, sub_strand_ids, term, year, teacher)


def generate_journal(con, user, school, scheme_doc_id):
    """Professional journal: one row per scheme lesson, pre-filled only with what is official (week, lesson, sub-strand, outcome).
    Every reflective field is left blank for the teacher - never written by the system."""
    s = get_document(con, user, scheme_doc_id); m = dict(s["content"]["meta"])
    titles = {r["id"]: r["title"] for r in con.execute("SELECT id,title FROM teachable_unit")}
    rows = K.journal_rows([r for r in s["content"]["rows"] if r.get("_unit_id")], titles); carry = ""
    for r in rows:
        if r["wk"]: carry = r["wk"]
        else: r["wk"] = carry
    c = {"kind": "journal", "status": DRAFT, "version": 1, "meta": m, "rows": rows,
         "prompts": ["Which lessons achieved their intended outcomes, and what is the evidence?", "Which learners need extra support or extension next term?",
                     "What will I change in my teaching approach, resources or assessment?", "Professional development undertaken or needed:"]}
    return _save(con, user, "journal", f"Professional Journal Grade {m['grade']} {m['learning_area']} Term {m['term']}", c, s["term"], s["year"], None, None, scheme_doc_id)


def find_or_make_scheme(con, user, school, grade, learning_area, term, approved_only=False):
    for d in list_documents(con, user, "scheme"):
        full = get_document(con, user, d["id"]); m = full["content"]["meta"]
        if str(m["grade"]) == str(grade) and m["learning_area"].lower() == learning_area.lower() and int(m["term"]) == int(term) \
                and int(m["year"] or 0) == int(school.year or 0) and (m.get("class_name") or "") == (school.class_name or ""):
            return d["id"]
    return generate_scheme(con, user, school, grade, learning_area, term, approved_only=approved_only)


# ---------------------------------------------------------------- v0.5: assignment / assessment papers
def generate_paper(con, user, school, kind, grade, learning_area, term, sub_strand_ids, *, unit_ids=None, ptype="", n_questions=5, total_marks=20,
                   difficulty="Mixed", distribution=None, date="", duration="", instructions="", year=None, llm=None, practical=None):
    """kind = assignment | assessment. Learner paper and teacher-only material are stored in separate sections of one draft document."""
    doc = curriculum.find_document(con, grade, learning_area); curriculum.verify_context(con, doc["id"], grade, learning_area)
    ids = [int(i) for i in sub_strand_ids]
    if not ids: raise ValueError("choose a sub-strand (or a strand / coverage range)")
    ctxs = [curriculum.context(con, i) for i in ids]
    if any(c["doc_id"] != doc["id"] for c in ctxs): raise ValueError("selected sub-strands do not belong to the active Grade %s %s curriculum" % (grade, learning_area))
    cu, links_of = [], {}
    for c in ctxs:
        us = curriculum.units(con, c["id"])
        if unit_ids: us = [u for u in us if u["id"] in {int(x) for x in unit_ids}]
        if not us: raise LookupError(f"no teachable units available for '{c['name']}' in the selected range - train the curriculum first")
        for u in us: cu.append((c, u)); links_of[u["id"]] = _unit_links(con, u)
    if practical is None: practical = any(w in (ptype or "") for w in ("Practical", "Performance"))
    qs, mat = papers.build(kind, cu, links_of, n_questions=n_questions, total_marks=total_marks, difficulty=difficulty, distribution=distribution, ptype=ptype, practical=practical)
    if llm:
        try: qs, mat = llm.questions(kind, cu, links_of, qs, mat, grade, doc["learning_area"])
        except Exception: pass
    probs = papers.validate(qs, mat, total_marks, {u["id"] for _, u in cu})
    if probs: raise ValueError("paper failed validation: " + "; ".join(probs))
    comps = list(dict.fromkeys(x for c in ctxs for x in (c["competencies"] or [])))
    rub = [r for c in ctxs for r in (c.get("rubric") or [])]
    label = "Assignment" if kind == "assignment" else "Assessment"
    inst = (["Write your name, admission number and class in the space provided.", "Answer all the questions. Show your working or evidence clearly."] +
            ([f"Submit on or before {date}."] if kind == "assignment" and date else []) + ([f"Time allowed: {duration}."] if duration else []) + ([instructions] if instructions else []))
    if kind == "assignment" and ptype:
        inst.insert(0, {"Group": "Work in your group; every member records their own contribution.", "Home": "Complete this work at home with only the help your teacher allows.",
                        "Research": "Use the library, textbooks or other sources your teacher approves and name them.", "Project": "Plan, carry out and present the project; keep evidence of each stage.",
                        "Practical": "Carry out the practical work safely under your teacher's guidance.", "Individual": "This is individual work."}.get(next((k for k in ("Group", "Home", "Research", "Project", "Practical", "Individual") if k in ptype), ""), "Answer as instructed."))
    meta = {"school_name": school.school_name, "logo_path": school.logo_path, "teacher": user.name or school.teacher_name, "teacher_id": user.id, "grade": str(grade),
            "learning_area": doc["learning_area"], "term": term, "year": year or school.year, "class_name": school.class_name,
            "strand": "; ".join(dict.fromkeys(c["strand_name"] or "" for c in ctxs)), "substrand": K._topic_name(ctxs),
            "curriculum_version": doc["curriculum_version"], "curriculum_version_no": doc.get("version_no"), "curriculum_doc_id": doc["id"],
            "type": ptype or label, "total_marks": int(total_marks), "duration": duration, "date": date, "difficulty": difficulty, "n_questions": len(qs),
            "units": [{"id": u["id"], "title": u["title"]} for _, u in cu]}
    content = {"kind": kind, "scope": "paper", "status": DRAFT, "version": 1, "meta": meta,
               "paper": {"title": f"{ptype or label}: {meta['substrand']}", "instructions": inst, "questions": qs},
               "teacher": papers.teacher_material(ctxs, qs, mat, kind, rub, practical, comps)}
    return _save(con, user, kind, f"{label} Grade {grade} {doc['learning_area']} {meta['substrand'][:50]} Term {term}", content, term, meta["year"], ctxs[0]["id"])


# ---------------------------------------------------------------- v0.5: professional journal entries (facts, planned content and suggestions kept apart)
JOURNAL_TYPES = ["Daily Teaching Journal", "Weekly Professional Reflection", "Lesson Reflection", "Learner Progress Reflection", "Teaching Challenges and Interventions", "Professional Development Reflection"]
_SUGGEST = {
    "Daily Teaching Journal": ["Consider noting which learners needed the most support today and what helped them.", "Consider recording one change you would make if you taught this lesson again."],
    "Weekly Professional Reflection": ["Consider comparing what the scheme planned this week with what you actually covered, and why any difference arose.", "Consider choosing one teaching strategy to try or improve next week."],
    "Lesson Reflection": ["Consider asking: which part of the lesson best matched the intended outcomes, and what is your evidence?", "Consider how the activities could be adjusted for learners who finished early or struggled."],
    "Learner Progress Reflection": ["Consider grouping learners by the evidence you hold (EE/ME/AE/BE) before deciding on support.", "Consider agreeing a short, specific follow-up for each group."],
    "Teaching Challenges and Interventions": ["Consider describing the challenge first (what you observed), then the cause you think is likely, then one intervention to try.", "Consider deciding how you will know the intervention worked."],
    "Professional Development Reflection": ["Consider naming one skill you want to develop and one source (colleague, course, reading) you will use.", "Consider how a recent professional development activity changed your planning."]}


def generate_journal_entry(con, user, school, entry_type, *, scheme_doc_id=None, row_index=None, week=None, date="", date_to="", notes=None, year=None, term=None,
                           grade=None, learning_area=None, class_name=""):
    """Never writes classroom events, learner results or challenges: those fields hold the teacher's own words or stay blank."""
    if entry_type not in JOURNAL_TYPES: raise ValueError("unknown journal entry type")
    notes = {k: (v or "").strip() for k, v in (notes or {}).items()}
    sections = []
    def sec(h, source, lines): sections.append({"heading": h, "source": source, "lines": [x for x in lines if x is not None]})
    planned, nxt, m = [], None, {}
    if scheme_doc_id:
        s = get_document(con, user, scheme_doc_id); m = dict(s["content"]["meta"]); rows = s["content"]["rows"]
        grade, learning_area, term, year = m["grade"], m["learning_area"], s["term"], s["year"]
        if entry_type in ("Weekly Professional Reflection",) and week:
            wk = None; sel = []
            for r in rows:
                if r.get("wk"): wk = r["wk"]
                if str(wk) == str(week) and r.get("_unit_id"): sel.append(r)
            planned = sel
        elif row_index is not None:
            r = rows[int(row_index)]
            if not r.get("_unit_id"): raise ValueError("that scheme row is a break or revision slot")
            planned = [r]; wk = next((x["wk"] for x in reversed(rows[:int(row_index) + 1]) if x.get("wk")), ""); week = week or wk
            later = [x for x in rows[int(row_index) + 1:] if x.get("_unit_id")]; nxt = later[0] if later else None
    ctxline = f"Grade {grade} {learning_area}" if grade else ""
    sec("Date and teaching context", "scheme+teacher", [f"Teacher: {user.name or school.teacher_name}", ctxline, f"Class: {class_name or m.get('class_name','')}".strip(), f"Term {term}, {year}" if term else None,
                                                       f"Week: {week}" if week else None, f"Date: {date}" + (f" to {date_to}" if date_to else "") if date else "Date: [teacher to enter]"])
    if planned:
        sec("Lessons covered", "scheme", ["PLANNED in the scheme of work (not a record that they were taught - teacher to confirm):"] + [f"Wk {r.get('wk') or week} Lesson {r['lsn']}: {r['substrand']} ({r['_unit_title']})" for r in planned])
        sec("Learning outcomes addressed", "scheme", ["Planned outcomes:"] + [x for r in planned for x in r["outcome"].splitlines()[1:]])
    else:
        sec("Lessons covered", "blank", ["[Teacher to complete]"]); sec("Learning outcomes addressed", "blank", ["[Teacher to complete]"])
    t = lambda k: [notes[k]] if notes.get(k) else None
    for h, key in (("Teaching approaches used", "approaches"), ("Learner participation", "participation"), ("Evidence of learning", "evidence"), ("Challenges encountered", "challenges"),
                   ("Learners requiring additional support", "support"), ("Interventions undertaken or proposed", "interventions")):
        sec(h, "teacher" if notes.get(key) else "blank", t(key) or ["[Teacher to complete - the system does not record classroom events or learner results]"])
    if entry_type in ("Daily Teaching Journal", "Lesson Reflection", "Weekly Professional Reflection") and not notes.get("evidence"):
        sections[-4]["lines"] = ["[Teacher to complete] No assessment results are stored for this lesson in this module."]
    sec("Reflection and improvement strategies", "teacher" if notes.get("reflection") else "blank", t("reflection") or ["[Teacher to complete]"])
    sec("AI suggestions for your reflection (prompts only - NOT a record of what happened)", "ai_suggestion", _SUGGEST[entry_type])
    if nxt: sec("Next steps", "scheme", [f"Next scheduled lesson: Wk {nxt.get('wk') or ''} Lesson {nxt['lsn']}: {nxt['substrand']} ({nxt['_unit_title']})"] + (t("next") or []))
    else: sec("Next steps", "teacher" if notes.get("next") else "blank", t("next") or ["[Teacher to complete]"])
    meta = {"school_name": school.school_name, "logo_path": school.logo_path, "teacher": user.name or school.teacher_name, "teacher_id": user.id, "grade": str(grade or ""),
            "learning_area": learning_area or "", "term": term or "", "year": year or school.year, "class_name": class_name, "entry_type": entry_type, "week": week, "date": date,
            "curriculum_version": m.get("curriculum_version"), "curriculum_doc_id": m.get("curriculum_doc_id"), "scheme_doc_id": scheme_doc_id}
    content = {"kind": "journal", "scope": "entry", "status": DRAFT, "version": 1, "meta": meta, "sections": sections,
               "legend": {"scheme": "From the approved scheme of work (planned)", "teacher": "Teacher-provided", "ai_suggestion": "AI suggestion - not a fact", "blank": "To be completed by the teacher"}}
    return _save(con, user, "journal", f"{entry_type} {learning_area or ''} {date or ''}".strip(), content, term, year or school.year, None, None, scheme_doc_id)


# ---------------------------------------------------------------- v0.5: weekly lesson plan package
def week_rows(con, user, scheme_doc_id, week):
    s = get_document(con, user, scheme_doc_id); out = []; wk = None
    for i, r in enumerate(s["content"]["rows"]):
        if r.get("wk"): wk = r["wk"]
        if str(wk) == str(week) and r.get("_unit_id"): out.append(i)
    return out


def _dates(start, end, n):
    """Consecutive teaching days (Mon-Fri) from `start`, up to `end`: a SUGGESTION the teacher may edit - not a timetable claim."""
    import datetime as d
    try: a = d.date.fromisoformat(start); b = d.date.fromisoformat(end) if end else None
    except Exception: return [""] * n
    out = []
    while len(out) < n:
        if a.weekday() < 5 and (b is None or a <= b): out.append(a.isoformat())
        elif b is not None and a > b: out.append("")
        a += d.timedelta(days=1)
        if len(out) < n and b is not None and a > b + d.timedelta(days=7): break
    return out + [""] * (n - len(out))


def generate_weekly_plans(con, user, school, scheme_doc_id, week, start_date="", end_date="", llm=None, venue="", start_time="", end_time=""):
    idxs = week_rows(con, user, scheme_doc_id, week)
    if not idxs: raise LookupError(f"week {week} has no scheduled lessons in this scheme (it may be a break week)")
    dates = [""] * len(idxs); ids = []   # no suggested dates: the teacher fills date and time in by hand
    start_date = end_date = start_time = end_time = ""
    for k, (i, dte) in enumerate(zip(idxs, dates)):
        ids.append(generate_lesson_plan(con, user, school, scheme_doc_id, i, llm, dte, f"{start_time} - {end_time}".strip(" -"), venue=venue))
    s = get_document(con, user, scheme_doc_id); m = s["content"]["meta"]
    pkg = {"kind": "lesson_plan_week", "status": DRAFT, "version": 1, "meta": {"school_name": school.school_name, "teacher": user.name or school.teacher_name, "grade": m["grade"],
           "learning_area": m["learning_area"], "term": s["term"], "year": s["year"], "week": week, "start_date": start_date, "end_date": end_date, "scheme_doc_id": scheme_doc_id,
           "curriculum_version": m.get("curriculum_version")}, "plans": ids, "lessons_in_week": len(ids)}
    pid = _save(con, user, "lesson_plan_week", f"Weekly Lesson Plans Grade {m['grade']} {m['learning_area']} Term {s['term']} Week {week}", pkg, s["term"], s["year"], None, None, scheme_doc_id)
    return {"package": pid, "plans": ids}


def regenerate_lesson(con, user, school, doc_id, llm=None):
    """Regenerate one whole lesson plan from its own teachable unit (new version; the teacher's date/venue entries are kept)."""
    d = get_document(con, user, doc_id)
    if d["kind"] != "lesson_plan": raise ValueError("not a lesson plan")
    if d["status"].startswith("APPROVED"): raise PermissionDenied("re-open approved documents before regenerating")
    c = d["content"]
    unit = next(u for u in curriculum.units(con, d["sub_strand_id"]) if u["id"] == d["unit_id"])
    ctx = curriculum.context(con, d["sub_strand_id"]); allu = curriculum.units(con, ctx["id"])
    prev_u = next((x for x in allu if x["seq"] == unit["seq"] - 1), None); next_u = next((x for x in allu if x["seq"] == unit["seq"] + 1), None)
    links = _unit_links(con, unit)
    c["lesson"] = llm.lesson(ctx, unit, prev_u, next_u, links) if llm else K.heuristic_lesson(ctx, unit, prev_u, next_u, links)
    probs = validate_lesson(ctx, unit, c["lesson"], links)
    if probs: raise ValueError("lesson plan failed validation: " + "; ".join(probs))
    return edit_document(con, user, doc_id, c, "regenerated lesson")
