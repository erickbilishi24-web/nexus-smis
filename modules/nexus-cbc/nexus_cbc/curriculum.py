"""Curriculum Retrieval Engine: read-only access to the structured curriculum database."""
import re
from . import db


def display_label(value):
    """Return a readable curriculum label without printed section-number codes.

    KICD designs often embed codes such as ``1.2.1.1`` in the same field as
    the strand/sub-strand title. The code remains available in the structured
    ``code``/``number`` columns and searchable source text; generated documents
    should display the title only.
    """
    text = re.sub(r"(?<!\d)\d+(?:\s*\.\s*\d+)+(?!\d)", " ", str(value or ""))
    return re.sub(r"\s{2,}", " ", text).strip(" \t:-")


def list_documents(con, active_only=True):
    return [dict(r) for r in con.execute("SELECT id,grade,learning_area,curriculum_version,file_name,pages,version_no,is_active,train_status FROM curriculum_document" + (" WHERE is_active=1" if active_only else "") + " ORDER BY CAST(grade AS INTEGER),learning_area")]


def find_document(con, grade, learning_area, version=None):
    """The ACTIVE curriculum version for the grade + learning area (strictly that grade and area - never a similar one)."""
    q = "SELECT * FROM curriculum_document WHERE grade=? AND lower(learning_area)=lower(?)"
    a = [str(grade), learning_area]
    if version: q += " AND (curriculum_version=? OR version_no=?)"; a += [version, version if str(version).isdigit() else -1]
    else: q += " AND is_active=1"
    q += " ORDER BY version_no DESC, id DESC"
    r = con.execute(q, a).fetchone()
    if not r: raise LookupError(f"No active curriculum for Grade {grade} {learning_area}")
    return dict(r)


def verify_context(con, doc_id, grade, learning_area):
    """Strict context filter run before any generation: the stored design must be exactly the requested grade and learning area."""
    r = con.execute("SELECT grade,learning_area,is_active FROM curriculum_document WHERE id=?", (doc_id,)).fetchone()
    if not r or str(r["grade"]) != str(grade) or (r["learning_area"] or "").lower() != (learning_area or "").lower():
        raise ValueError(f"curriculum context could not be verified for Grade {grade} {learning_area}; generation stopped for review")
    return True


def versions(con, grade, learning_area):
    out = []
    for r in con.execute("SELECT id,version_no,curriculum_version,file_name,uploaded_at,uploaded_by,trained_at,train_status,is_active,supersedes,changes FROM curriculum_document WHERE grade=? AND lower(learning_area)=lower(?) ORDER BY version_no DESC", (str(grade), learning_area)):
        d = dict(r); d["changes"] = db.unj(d["changes"])
        s = con.execute("SELECT COUNT(*) n, COALESCE(SUM(suggested_lessons),0) l, COALESCE(SUM(allocated_lessons),0) al FROM sub_strand WHERE doc_id=?", (d["id"],)).fetchone()
        d["strands"] = con.execute("SELECT COUNT(*) FROM strand WHERE doc_id=?", (d["id"],)).fetchone()[0]
        d["sub_strands"], d["official_lessons"], d["allocated_lessons"] = s["n"], s["l"], s["al"]
        d["units"] = con.execute("SELECT COUNT(*) FROM teachable_unit t JOIN sub_strand x ON x.id=t.sub_strand_id WHERE x.doc_id=?", (d["id"],)).fetchone()[0]
        out.append(d)
    return out


def tree(con):
    """Grade -> learning area -> active design (+ newest pending upload), for the management dashboard."""
    def gkey(g):
        g = str(g or ""); return (-2, g) if g.upper().startswith("PP") else (int(g), "") if g.isdigit() else (99, g)
    fams = {}
    for r in con.execute("SELECT * FROM curriculum_document ORDER BY version_no, id"): fams.setdefault(r["family_key"], []).append(dict(r))
    out = {}
    for f, docs in fams.items():
        act = next((d for d in reversed(docs) if d["is_active"]), None); newest = docs[-1]
        cur = act or newest
        s = con.execute("SELECT COUNT(*) n, COALESCE(SUM(suggested_lessons),0) l, COALESCE(SUM(allocated_lessons),0) al FROM sub_strand WHERE doc_id=?", (cur["id"],)).fetchone()
        job = con.execute("SELECT id,status,stage,stage_no FROM train_job WHERE doc_id IN (%s) ORDER BY id DESC LIMIT 1" % ",".join(str(d["id"]) for d in docs)).fetchone()
        row = {"id": cur["id"], "grade": cur["grade"], "learning_area": cur["learning_area"], "file_name": cur["file_name"], "version_no": cur["version_no"],
               "curriculum_version": cur["curriculum_version"], "uploaded_at": cur["uploaded_at"] or cur["ingested_at"], "trained_at": cur["trained_at"],
               "status": cur["train_status"], "is_active": bool(cur["is_active"]), "strands": con.execute("SELECT COUNT(*) FROM strand WHERE doc_id=?", (cur["id"],)).fetchone()[0],
               "sub_strands": s["n"], "official_lessons": s["l"], "allocated_lessons": s["al"], "lessons_note": "Lessons allocated by the school (not stated in the KICD design)" if s["al"] else None,
               "needs_review": bool(cur.get("needs_review")), "review_reasons": db.unj(cur.get("review_reasons")) if cur.get("review_reasons") else [], "versions": len(docs), "job": dict(job) if job else None,
               "units": con.execute("SELECT COUNT(*) FROM teachable_unit t JOIN sub_strand x ON x.id=t.sub_strand_id WHERE x.doc_id=?", (cur["id"],)).fetchone()[0],
               "pending": ({"id": newest["id"], "version_no": newest["version_no"], "status": newest["train_status"], "file_name": newest["file_name"]} if newest["id"] != cur["id"] and not newest["is_active"] else None)}
        out.setdefault(str(cur["grade"]), []).append(row)
    return [{"grade": g, "areas": sorted(v, key=lambda x: x["learning_area"].lower())} for g, v in sorted(out.items(), key=lambda kv: gkey(kv[0]))]


def diff_versions(con, old_id, new_id):
    """Changes detected between two versions of one design (by sub-strand code)."""
    def snap(i): return {r["code"]: (r["name"], r["suggested_lessons"]) for r in con.execute("SELECT code,name,suggested_lessons FROM sub_strand WHERE doc_id=?", (i,))}
    a, b = snap(old_id), snap(new_id)
    return {"added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b)),
            "renamed": sorted(c for c in set(a) & set(b) if a[c][0].lower() != b[c][0].lower()),
            "lessons_changed": sorted(c for c in set(a) & set(b) if a[c][1] != b[c][1]),
            "old_sub_strands": len(a), "new_sub_strands": len(b), "old_lessons": sum(x[1] or 0 for x in a.values()), "new_lessons": sum(x[1] or 0 for x in b.values())}


# ---------------------------------------------------------------- retrieval index (the relational tables stay authoritative)
def index_document(con, doc_id):
    d = con.execute("SELECT grade,learning_area,family_key FROM curriculum_document WHERE id=?", (doc_id,)).fetchone()
    try:
        con.execute("DELETE FROM curriculum_fts WHERE doc_id=?", (doc_id,))
        n = 0
        for s in con.execute("SELECT s.id,s.code,s.name,st.name sn FROM sub_strand s LEFT JOIN strand st ON st.id=s.strand_id WHERE s.doc_id=?", (doc_id,)).fetchall():
            rows = [("sub_strand", f"{s['sn'] or ''} {s['code']} {s['name']}")]
            rows += [("slo", x["text"]) for x in con.execute("SELECT text FROM slo WHERE sub_strand_id=?", (s["id"],))]
            rows += [("experience", x["text"]) for x in con.execute("SELECT text FROM experience WHERE sub_strand_id=?", (s["id"],))]
            rows += [("kiq", x["text"]) for x in con.execute("SELECT text FROM kiq WHERE sub_strand_id=?", (s["id"],))]
            rows += [("unit", x["title"]) for x in con.execute("SELECT title FROM teachable_unit WHERE sub_strand_id=?", (s["id"],))]
            for kind, text in rows:
                con.execute("INSERT INTO curriculum_fts(text,doc_id,sub_strand_id,kind,family) VALUES(?,?,?,?,?)", (text, doc_id, s["id"], kind, d["family_key"])); n += 1
    except Exception:
        n = -1
    con.execute("UPDATE curriculum_document SET index_version=? WHERE id=?", (db.INDEX_VERSION, doc_id))
    con.execute("DELETE FROM retrieval_cache WHERE family=?", (d["family_key"],))
    con.commit(); return n


def search(con, grade, learning_area, query, limit=20):
    """Full-text retrieval HARD-constrained to the active design of one grade + learning area (no cross-area leakage)."""
    doc = find_document(con, grade, learning_area)
    terms = [t for t in "".join(ch if ch.isalnum() else " " for ch in query).split() if len(t) > 1]
    if not terms: return []
    try:
        q = " OR ".join(f'"{t}"' for t in terms)
        rows = con.execute("SELECT kind,sub_strand_id,text FROM curriculum_fts WHERE curriculum_fts MATCH ? AND doc_id=? ORDER BY rank LIMIT ?", (q, doc["id"], limit)).fetchall()
    except Exception:
        rows = []
    return [{"kind": r["kind"], "sub_strand_id": r["sub_strand_id"], "text": r["text"], "doc_id": doc["id"], "version_no": doc["version_no"]} for r in rows]


def sub_strands(con, doc_id):
    rows = con.execute("""SELECT s.*, st.number AS strand_no, st.name AS strand_name FROM sub_strand s
        LEFT JOIN strand st ON st.id=s.strand_id WHERE s.doc_id=? ORDER BY s.id""", (doc_id,)).fetchall()
    return [context(con, r["id"]) for r in rows]


def context(con, sub_strand_id):
    r = con.execute("""SELECT s.*, st.number AS strand_no, st.name AS strand_name, d.grade, d.learning_area,
        d.curriculum_version, d.file_name, d.area_resources FROM sub_strand s LEFT JOIN strand st ON st.id=s.strand_id
        JOIN curriculum_document d ON d.id=s.doc_id WHERE s.id=?""", (sub_strand_id,)).fetchone()
    if not r: raise LookupError(sub_strand_id)
    c = dict(r)
    for k in ("competencies", "values_", "pcis", "links"):
        c[k] = db.unj(c[k]) or []
    c["official_lessons"] = c.pop("suggested_lessons")
    c["lessons"] = c["official_lessons"] if c["official_lessons"] is not None else c.get("allocated_lessons")
    c["lessons_note"] = "Lessons allocated by the school (not stated in the KICD design)" if c.get("lessons_source") == "school_allocation" else None
    c["slos"] = [dict(x) for x in con.execute("SELECT id,letter,text,raw_text,kind FROM slo WHERE sub_strand_id=? ORDER BY letter", (sub_strand_id,))]
    c["exps"] = [dict(x) for x in con.execute("SELECT id,idx,text FROM experience WHERE sub_strand_id=? ORDER BY idx", (sub_strand_id,))]
    c["kiqs"] = [dict(x) for x in con.execute("SELECT id,idx,text FROM kiq WHERE sub_strand_id=? ORDER BY idx", (sub_strand_id,))]
    # rubric rows of the group this sub-strand belongs to
    after = [x for x in con.execute("SELECT DISTINCT after_sub_strand_id AS a FROM rubric_row WHERE doc_id=? ORDER BY a", (c["doc_id"],)) if x["a"]]
    group_end = next((x["a"] for x in after if x["a"] >= sub_strand_id), None)
    prev_end = max([x["a"] for x in after if x["a"] < sub_strand_id], default=0)
    c["rubric"] = [dict(x) for x in con.execute("SELECT indicator,exceeds,meets,approaches,below FROM rubric_row WHERE after_sub_strand_id=?", (group_end,))] if group_end and group_end > prev_end else []
    return c


def units(con, sub_strand_id, status=None):
    q = "SELECT * FROM teachable_unit WHERE sub_strand_id=?"
    a = [sub_strand_id]
    if status: q += " AND status=?"; a.append(status)
    out = []
    for r in con.execute(q + " ORDER BY seq", a):
        u = dict(r); u["detail"] = db.unj(u["detail"]); out.append(u)
    return out
