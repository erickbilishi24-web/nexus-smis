"""Safe additive seeding for clearly labelled AI-provisional curriculum scaffolds."""
import json
import os
import re
from . import db, curriculum

REASONS = [
    "AI-generated planning scaffold; not official KICD",
    "source curriculum tables were not verified",
    "teacher review required",
    "suggested lesson counts are provisional planning allocations",
]


def _json(value):
    return json.dumps(value if value is not None else [], ensure_ascii=False)


def _grade(value):
    text = str(value or "").strip()
    match = re.fullmatch(r"grade\s*(\d{1,2})", text, re.IGNORECASE)
    return match.group(1) if match else text


def _area(value, grade):
    text = re.sub(r"\s+", " ", str(value or "").strip())
    key = text.lower()
    aliases = {
        "ict skills": "Information and Communication Technology",
        "information and communication technology": "Information and Communication Technology",
        "metal technology (listed as metalwork)": "Metal Technology",
        "wood technology (listed as woodwork)": "Wood Technology",
        "electrical technology (listed as electricity)": "Electrical Technology",
        "german (optional)": "German",
    }
    if key == "kiswahili (kenya sign language for grade 2 not listed separately)":
        return "Kiswahili Activities" if _grade(grade) in {"1", "2", "3"} else "Kiswahili Lugha"
    if key == "kiswahili" and _grade(grade) in {"10", "11", "12"}:
        return "Kiswahili Lugha"
    return aliases.get(key, text)


def _repair_existing_provisional_names(con):
    """Align legacy records with the selector catalogue without demoting official content."""
    rows = con.execute("SELECT id,grade,learning_area,train_status,is_active FROM curriculum_document").fetchall()
    for row in rows:
        grade, area = _grade(row["grade"]), _area(row["learning_area"], row["grade"])
        official = con.execute(
            "SELECT id FROM curriculum_document WHERE grade=? AND lower(learning_area)=lower(?) AND is_active=1 AND train_status<>'AI_PROVISIONAL' AND id<>? LIMIT 1",
            (grade, area, row["id"]),
        ).fetchone()
        active = row["is_active"]
        if row["train_status"] == "AI_PROVISIONAL" and official:
            active = 0
        if grade == row["grade"] and area == row["learning_area"] and active == row["is_active"]:
            continue
        con.execute(
            "UPDATE curriculum_document SET grade=?, learning_area=?, family_key=?, is_active=? WHERE id=?",
            (grade, area, f"{grade}|{area.lower()}", active, row["id"]),
        )


def _backfill_units(con):
    """Create review-required planning units where a design has structure but no units."""
    subs = con.execute("""SELECT s.id,s.name,s.suggested_lessons,s.allocated_lessons,
        s.resources,st.name AS strand_name FROM sub_strand s
        JOIN curriculum_document d ON d.id=s.doc_id LEFT JOIN strand st ON st.id=s.strand_id
        WHERE d.is_active=1 AND NOT EXISTS
        (SELECT 1 FROM teachable_unit u WHERE u.sub_strand_id=s.id) ORDER BY s.id""").fetchall()
    created = 0
    for sub in subs:
        outcomes = [r["text"] for r in con.execute("SELECT text FROM slo WHERE sub_strand_id=? ORDER BY letter", (sub["id"],))]
        experiences = [r["text"] for r in con.execute("SELECT text FROM experience WHERE sub_strand_id=? ORDER BY idx", (sub["id"],))]
        inquiry = [r["text"] for r in con.execute("SELECT text FROM kiq WHERE sub_strand_id=? ORDER BY idx", (sub["id"],))]
        raw_resources = sub["resources"]
        try:
            resources = json.loads(raw_resources) if raw_resources else []
        except (TypeError, ValueError):
            resources = [str(raw_resources)] if raw_resources else []
        if not isinstance(resources, list):
            resources = [resources]
        count = max(1, int(sub["suggested_lessons"] or sub["allocated_lessons"] or 1))
        for seq in range(1, count + 1):
            title = str(sub["name"] or "Curriculum learning unit")
            if count > 1:
                title = f"{title} — Unit {seq} of {count}"
            detail = {
                "basis": "AI-derived from the stored strand and sub-strand curriculum context",
                "strand": sub["strand_name"],
                "sub_strand": sub["name"],
                "specific_learning_outcomes": outcomes,
                "suggested_learning_experiences": experiences,
                "key_inquiry_questions": inquiry,
                "resources": resources,
                "planning_sequence": seq,
                "planning_units": count,
            }
            con.execute("""INSERT OR IGNORE INTO teachable_unit
                (sub_strand_id,seq,title,detail,status,generator,confidence,created_at)
                VALUES(?,?,?,?,?,?,?,?)""", (sub["id"], seq, title, _json(detail), "DRAFT_REVIEW_REQUIRED", "AI-provisional", 0.25, db.now()))
            created += 1
    return created


def _repair_unit_details(con):
    """Make older AI units compatible with every professional-document renderer."""
    rows = con.execute("""SELECT u.id,u.detail,u.title,u.sub_strand_id FROM teachable_unit u
        JOIN sub_strand s ON s.id=u.sub_strand_id JOIN curriculum_document d ON d.id=s.doc_id
        WHERE d.is_active=1 AND lower(COALESCE(u.generator,''))='ai-provisional'""").fetchall()
    repaired = 0
    for row in rows:
        try:
            detail = json.loads(row["detail"] or "{}") or {}
        except (TypeError, ValueError):
            detail = {}
        slos = con.execute("SELECT letter,text,kind FROM slo WHERE sub_strand_id=? ORDER BY letter", (row["sub_strand_id"],)).fetchall()
        texts = [str(s["text"] or "").strip() for s in slos if str(s["text"] or "").strip()]
        by_kind = {str(s["kind"] or "").lower(): str(s["text"] or "").strip() for s in slos if str(s["text"] or "").strip()}
        source = detail.get("specific_learning_outcomes") or texts
        if not isinstance(source, list): source = [str(source)]
        outcomes = detail.get("outcomes") if isinstance(detail.get("outcomes"), dict) else {}
        outcomes.setdefault("knowledge", by_kind.get("knowledge") or (source[0] if source else f"Explain the main ideas in {row['title']}"))
        outcomes.setdefault("skill", by_kind.get("skill") or (source[1] if len(source) > 1 else outcomes["knowledge"]))
        outcomes.setdefault("attitude", by_kind.get("attitudinal") or by_kind.get("attitude") or (source[2] if len(source) > 2 else "Work cooperatively and responsibly during the learning activity"))
        exps = [r["text"] for r in con.execute("SELECT text FROM experience WHERE sub_strand_id=? ORDER BY idx", (row["sub_strand_id"],))]
        kiqs = [r["text"] for r in con.execute("SELECT text FROM kiq WHERE sub_strand_id=? ORDER BY idx", (row["sub_strand_id"],))]
        changed = False
        defaults = {
            "focus": row["title"], "outcomes": outcomes, "specific_learning_outcomes": source,
            "activities": exps, "suggested_learning_experiences": exps, "kiq": kiqs,
            "key_inquiry_questions": kiqs, "inquiry_question": kiqs[0] if kiqs else "",
            "resources": detail.get("resources") or [], "assessment_kind": "written",
            "stage": "AI provisional", "enum": None, "slo_letters": [s["letter"] for s in slos],
            "exp_idx": [i + 1 for i in range(len(exps))], "kiq_idx": [i + 1 for i in range(len(kiqs))],
        }
        for key, value in defaults.items():
            if key not in detail or detail[key] in (None, "", []): detail[key] = value; changed = True
        if detail.get("outcomes") != outcomes: detail["outcomes"] = outcomes; changed = True
        if changed:
            con.execute("UPDATE teachable_unit SET detail=?, status='DRAFT_REVIEW_REQUIRED', generator='AI-provisional' WHERE id=?", (_json(detail), row["id"]))
            repaired += 1
    return repaired


def _backfill_unit_gaps(con):
    """Expand incomplete AI-provisional sub-strands to their allocated lesson count."""
    rows = con.execute("""SELECT s.id,s.name,s.suggested_lessons,s.allocated_lessons,s.resources, d.grade,d.learning_area
        FROM sub_strand s JOIN curriculum_document d ON d.id=s.doc_id
        WHERE d.is_active=1 AND d.train_status='AI_PROVISIONAL'""").fetchall()
    created = 0
    for sub in rows:
        expected = max(1, int(sub["suggested_lessons"] or sub["allocated_lessons"] or 1))
        existing = con.execute("SELECT COUNT(*) FROM teachable_unit WHERE sub_strand_id=?", (sub["id"],)).fetchone()[0]
        if existing >= expected: continue
        slos = con.execute("SELECT letter,text,kind,id FROM slo WHERE sub_strand_id=? ORDER BY letter", (sub["id"],)).fetchall()
        exps = con.execute("SELECT idx,text,id FROM experience WHERE sub_strand_id=? ORDER BY idx", (sub["id"],)).fetchall()
        kiqs = con.execute("SELECT idx,text,id FROM kiq WHERE sub_strand_id=? ORDER BY idx", (sub["id"],)).fetchall()
        by_kind = {str(s["kind"] or "").lower(): str(s["text"] or "").strip() for s in slos if str(s["text"] or "").strip()}
        knowledge = by_kind.get("knowledge") or (str(slos[0]["text"]) if slos else f"Explain the main ideas in {sub['name']}")
        skill = by_kind.get("skill") or (str(slos[1]["text"]) if len(slos) > 1 else knowledge)
        attitude = by_kind.get("attitudinal") or by_kind.get("attitude") or (str(slos[2]["text"]) if len(slos) > 2 else "Work carefully and responsibly during the learning activity")
        raw_resources = sub["resources"]
        try: resources = json.loads(raw_resources) if raw_resources else []
        except (TypeError, ValueError): resources = [str(raw_resources)] if raw_resources else []
        if not isinstance(resources, list): resources = [resources]
        for seq in range(existing + 1, expected + 1):
            exp = exps[(seq - 1) % len(exps)] if exps else None
            focus = str(exp["text"] if exp and exp["text"] else sub["name"]).strip().rstrip(".")
            title = f"{sub['name']} — Unit {seq} of {expected}"
            detail = {"focus": focus, "outcomes": {"knowledge": knowledge, "skill": skill, "attitude": attitude},
                      "resources": resources, "activities": [e["text"] for e in exps],
                      "suggested_learning_experiences": [e["text"] for e in exps], "kiq": [k["text"] for k in kiqs],
                      "key_inquiry_questions": [k["text"] for k in kiqs], "inquiry_question": kiqs[0]["text"] if kiqs else "",
                      "assessment_kind": "practical" if exp and re.search(r"test|investigate|measure|use|construct|perform", focus, re.I) else "written",
                      "stage": "AI provisional", "planning_sequence": seq, "planning_units": expected}
            uid = con.execute("""INSERT INTO teachable_unit(sub_strand_id,seq,title,detail,status,generator,confidence,created_at)
                VALUES(?,?,?,?,?,?,?,?)""", (sub["id"], seq, title, _json(detail), "DRAFT_REVIEW_REQUIRED", "AI-provisional", 0.25, db.now())).lastrowid
            for s in slos: con.execute("INSERT OR IGNORE INTO unit_slo VALUES(?,?,?)", (uid, s["id"], "ai_mapped"))
            if exp: con.execute("INSERT OR IGNORE INTO unit_experience VALUES(?,?,?)", (uid, exp["id"], "ai_mapped"))
            for k in kiqs: con.execute("INSERT OR IGNORE INTO unit_kiq VALUES(?,?)", (uid, k["id"]))
            created += 1
    return created


def seed(con, package_path):
    """Import only missing grade/area families; repeated calls are no-ops."""
    if not package_path or not os.path.exists(package_path):
        return {"imported": 0, "skipped": 0, "units": 0}
    with open(package_path, encoding="utf-8") as fh:
        payload = json.load(fh)
    if payload.get("format") != "nexus-ai-provisional-v1":
        raise ValueError("unsupported AI-provisional curriculum package")
    # Gunicorn starts more than one worker.  Serialize the check-and-insert
    # sequence so two workers cannot both observe a missing SHA and collide
    # on curriculum_document.sha256 during startup.
    con.execute("BEGIN IMMEDIATE")
    _repair_existing_provisional_names(con)
    imported = skipped = unit_count = 0
    indexed_doc_ids = []
    for item in payload.get("records", []):
        grade = _grade(item.get("grade"))
        area = _area(item.get("learning_area"), grade)
        if not grade or not area:
            continue
        active = con.execute("SELECT id FROM curriculum_document WHERE grade=? AND lower(learning_area)=lower(?) AND is_active=1 LIMIT 1", (grade, area)).fetchone()
        if active:
            skipped += 1
            continue
        sha = item.get("sha256") or f"ai-provisional:{grade}|{area}".lower()
        existing = con.execute("SELECT id FROM curriculum_document WHERE sha256=? LIMIT 1", (sha,)).fetchone()
        if existing:
            skipped += 1
            continue
        reasons = item.get("review_reasons") or REASONS
        cur = con.execute("""INSERT INTO curriculum_document
            (file_name,zip_member,sha256,grade,learning_area,curriculum_version,pages,status,issues,ingested_at,
             family_key,version_no,is_active,train_status,needs_review,review_reasons,area_resources,weekly_lessons,teaching_weeks)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (item.get("file_name") or f"AI provisional Grade {grade} {area}.json", item.get("zip_member"), sha,
             grade, area, "AI-PROVISIONAL", item.get("pages"), "ai_provisional", _json(item.get("issues") or reasons),
             db.now(), f"{grade}|{area.lower()}", 1, 1, "AI_PROVISIONAL", 1, _json(reasons),
             _json(item.get("area_resources") or []), item.get("weekly_lessons"), item.get("teaching_weeks")))
        doc_id = cur.lastrowid
        strand_ids = {}
        for strand in item.get("strands", []):
            cur = con.execute("INSERT INTO strand(doc_id,number,name) VALUES(?,?,?)", (doc_id, str(strand.get("number", "")), strand.get("name", "")))
            strand_ids[str(strand.get("number", ""))] = cur.lastrowid
            for sub in strand.get("sub_strands", []):
                values = (doc_id, cur.lastrowid, sub.get("code") or f"AI.{cur.lastrowid}", sub.get("name", ""), sub.get("raw_name") or sub.get("name", ""),
                          sub.get("suggested_lessons"), sub.get("allocated_lessons"), "ai_provisional", sub.get("pdf_page_start"), sub.get("pdf_page_end"), sub.get("printed_page_start"),
                          _json(sub.get("competencies")), _json(sub.get("values_")), _json(sub.get("pcis")), _json(sub.get("links")), sub.get("assessment_methods"), _json(sub.get("resources")), sub.get("non_formal"))
                sid = con.execute("""INSERT INTO sub_strand(doc_id,strand_id,code,name,raw_name,suggested_lessons,allocated_lessons,lessons_source,pdf_page_start,pdf_page_end,printed_page_start,competencies,values_,pcis,links,assessment_methods,resources,non_formal)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values).lastrowid
                for slo in sub.get("slos", []):
                    con.execute("INSERT INTO slo(sub_strand_id,letter,text,raw_text,kind,pdf_page) VALUES(?,?,?,?,?,?)", (sid, slo.get("letter", ""), slo.get("text", ""), slo.get("raw_text") or slo.get("text", ""), slo.get("kind"), slo.get("pdf_page")))
                for exp in sub.get("experiences", []):
                    con.execute("INSERT INTO experience(sub_strand_id,idx,text,raw_text) VALUES(?,?,?,?)", (sid, exp.get("idx", 1), exp.get("text", ""), exp.get("raw_text") or exp.get("text", "")))
                for kiq in sub.get("kiqs", []):
                    con.execute("INSERT INTO kiq(sub_strand_id,idx,text) VALUES(?,?,?)", (sid, kiq.get("idx", 1), kiq.get("text", "")))
                for unit in sub.get("units", []):
                    con.execute("INSERT INTO teachable_unit(sub_strand_id,seq,title,detail,status,generator,confidence,created_at) VALUES(?,?,?,?,?,?,?,?)", (sid, unit.get("seq", 1), unit.get("title", ""), json.dumps(unit.get("detail") or {}, ensure_ascii=False), "DRAFT_REVIEW_REQUIRED", "AI-provisional", float(unit.get("confidence") or 0.25), db.now()))
                    unit_count += 1
        indexed_doc_ids.append(doc_id)
        imported += 1
    con.commit()
    for doc_id in indexed_doc_ids:
        curriculum.index_document(con, doc_id)
    con.execute("BEGIN IMMEDIATE")
    unit_count += _backfill_units(con)
    unit_count += _backfill_unit_gaps(con)
    _repair_unit_details(con)
    con.commit()
    return {"imported": imported, "skipped": skipped, "units": unit_count}
