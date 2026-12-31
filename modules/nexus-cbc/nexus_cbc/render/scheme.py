import re
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from . import common as C
from .. import config, units as U

TERMS = {1: "ONE", 2: "TWO", 3: "THREE"}
LEAD = "By the end of the lesson, the learner should be able to:"

_DISPLAY_ONLY = (
    re.compile(r"^\s*by the end of the (?:sub[- ]?strand|strand)\b[^:]*:?\s*", re.I),
    re.compile(r"^\s*specific learning outcomes?\s*:?[\s-]*", re.I),
    re.compile(r"^\s*(?:the )?learner is guided to\s*:?\s*", re.I),
    re.compile(r"^\s*(?:core competencies?|pertinent and contemporary issues?|links? to other (?:learning )?areas?)\s*:?[\s-]*", re.I),
)


def _display_text(value):
    """Remove source-section labels only from generated Scheme display cells."""
    if not value:
        return ""
    # These labels occasionally occur inline in OCR/table extraction output.
    # Remove the label, but retain the surrounding official activity text.
    value = re.sub(r"\bSpecific Learning Outcomes?\b", "", str(value), flags=re.I)
    value = re.sub(r"\ba\s+Pertinent and Contemporary Issues?\b", "a relevant community issue", value, flags=re.I)
    value = re.sub(r"\bPertinent and Contemporary Issues?\b", "a relevant community issue", value, flags=re.I)
    value = re.sub(r"\bpertinent issues?\b", "relevant community issues", value, flags=re.I)
    value = re.sub(r"\bCore Competencies?\s*:?", "", value, flags=re.I)
    kept = []
    for part in re.split(r"[\n•]+", value):
        text = re.sub(r"\s+", " ", part).strip(" .;:-")
        if not text:
            continue
        for pattern in _DISPLAY_ONLY:
            text = pattern.sub("", text).strip(" .;:-")
        if text:
            kept.append(text)
    return "\n".join(kept)


def scheme_rows(rows, con=None, covered=None):
    """Turn placed units into plain row dicts - the content stored with the document and shown in the table."""
    from .. import units as UN
    out = []; seen = list(covered or [])
    for r in rows:
        if r.get("break"):
            out.append({"wk": str(r["wk"]), "lsn": "", "strand": "", "substrand": "HALF-TERM BREAK - no teaching lessons", "outcome": "", "kiq": "", "experience": "", "resources": "",
                        "assessment": "", "refl": "", "_break": True, "_unit_id": None}); continue
        if r.get("filler"):
            last = r.get("last_slot")
            topics = _revision_topics(seen, r["wk"], r["lsn"], last)
            practice_label = "End-of-term assessment" if last else (f"Applied practice: {', '.join(topics)}" if topics else "Applied learning workshop")
            practice_outcome = (f"Learners connect {', '.join(topics)} through a {_revision_mode(r['wk'], r['lsn'])}." if topics else "Learners connect the work covered through a practical learning activity.")
            out.append({"wk": str(r["wk"]) if r["first_of_week"] else "", "lsn": str(r["lsn"]), "strand": "", "substrand": practice_label,
                        "outcome": practice_outcome if not last else "Learners demonstrate understanding of the work taught and explain corrections.", "kiq": "" if last else _revision_kiq(topics), "experience": _revision_activity(topics, r["wk"], r["lsn"], last),
                        "resources": ", ".join(_revision_resources(topics, r["wk"], r["lsn"], last)), "assessment": "Written exercise Observation" if not last else "End-of-term written assessment", "refl": "",
                        "_filler": True, "_unit_id": None}); continue
        ctx, u = r["ctx"], r["unit"]
        from ..curriculum import display_label
        strand_label = display_label(ctx["strand_name"])
        sub_strand_label = display_label(ctx["name"])
        if sub_strand_label not in seen: seen.append(sub_strand_label)
        d = u["detail"]; o = d["outcomes"]
        links = r["links"]
        exp_texts = [e["text"] for e in links["exp"]]
        stage = d.get("stage") or ""
        suffix = {"introductory examples": " (introductory examples)", "guided practice": " (guided practice)", "application problems": " (application problems)"}.get(stage, "")
        if d.get("enum"): suffix = f", focusing on {U.fmt_list(d['enum'])}" if False else suffix
        exp_parts = [_display_text(t) for t in exp_texts[:2]]
        exp_parts = [t for t in exp_parts if t]
        if exp_parts:
            exp = "\n".join(t[:1].lower() + t[1:].rstrip(".") + (suffix if i == len(exp_parts) - 1 else "") for i, t in enumerate(exp_parts))
        else:
            exp = _display_text(d["focus"][:1].lower() + d["focus"][1:])
        res = ", ".join(d.get("resources") or U.resources_for(ctx, {"title": u["title"], "focus": d["focus"], "exp_idx": [e["idx"] for e in links["exp"]]}))
        kiq = "\n".join(k["text"] for k in links["kiq"]) or U.inquiry_for({"title": u["title"], "focus": d["focus"]}, ctx)
        out.append({"wk": str(r["wk"]) if r["first_of_week"] else "", "lsn": str(r["lsn"]), "strand": strand_label, "substrand": sub_strand_label,
                    "outcome": LEAD + "\n" + "\n".join(f"{l}) {C.clean_outcome_label(_display_text(x))}" for l, x in zip("abc", (o["knowledge"], o["skill"], o["attitude"])) if C.clean_outcome_label(_display_text(x))),
                    "kiq": kiq, "experience": exp, "resources": res, "assessment": _assess(d), "refl": "",
                    "_unit_id": u["id"], "_unit_title": u["title"], "_substrand_id": ctx["id"]})
    return out


def _revision_topics(seen, week, lesson, last=False):
    if not seen: return []
    n = len(seen); w = int(week) if str(week).isdigit() else 1; l = int(lesson or 1)
    start = ((w - 1) * 3 + l - 1) % n
    return [seen[(start + i) % n] for i in range(min(2, n))]


def _revision_kiq(topics):
    if not topics: return "What evidence shows that the learner can apply the work covered?"
    return "How are the ideas in " + ", ".join(topics) + " connected when solving a practical problem?"


def _revision_activity(topics, week, lesson, last=False):
    if last: return "Learners complete an end-of-term written assessment covering the work taught and explain corrections after marking."
    mode = _revision_mode(week, lesson)
    topic_text = ", ".join(topics) if topics else "the work covered"
    return f"Learners use a {mode} to apply {topic_text}, answer one application task, compare evidence with a partner, and correct one misconception."


def _revision_mode(week, lesson):
    modes = ["concept-map activity", "station activity", "peer challenge", "practical demonstration"]
    w = int(week) if str(week).isdigit() else 1; l = int(lesson or 1)
    return modes[((w - 1) * 3 + l - 1) % len(modes)]


def _revision_resources(topics, week=1, lesson=1, last=False):
    if last: return ["assessment paper", "learner's exercise book", "marking guide"]
    choices = [["concept-map cards", "class notes", "manila paper"], ["topic cards", "farm samples or photographs", "observation checklist"], ["peer-question cards", "exercise books", "practice worksheet"], ["locally available materials", "class notes", "teacher checklist"]]
    w = int(week) if str(week).isdigit() else 1; l = int(lesson or 1)
    return choices[((w - 1) * 3 + l - 1) % len(choices)] if topics else choices[0]


def _assess(d):
    kind = d.get("assessment_kind", "oral")
    return {"oral": "Oral questions Observation", "written": "Oral questions Written exercise Observation", "practical": "Oral questions Practical task Observation",
            "performance": "Written exercise Observation"}.get(kind, "Oral questions Observation")


def build(content, path, layout=None):
    layout = layout or config.DEFAULT_SCHEME_LAYOUT
    cols = config.SCHEME_LAYOUTS[layout]
    m = content["meta"]
    d = C.new_doc(landscape=True, margin=0.55)
    C.header(d, m.get("school_name"), m.get("logo_path"), content["status"], f"v{content.get('version', 1)}")
    p = d.add_paragraph(); r = p.add_run(f"{m['learning_area'].upper()} SCHEMES OF WORK GRADE {m['grade']}"); r.bold = True; r.font.size = Pt(14)
    p2 = d.add_paragraph()
    r = p2.add_run(f"NAME OF THE TEACHER: {m.get('teacher','')}\t\tSCHOOL: {m.get('school_name','')}\tTERM: {TERMS.get(int(m['term']), m['term'])}\tYEAR: {m['year']}" + (f"\tCLASS: {m['class_name']}" if m.get("class_name") else ""))
    r.bold = True; r.font.size = Pt(10)
    widths = [config.SCHEME_WIDTHS[k] for k, _ in cols]
    t = d.add_table(rows=1, cols=len(cols)); C.borders(t)
    for i, (k, h) in enumerate(cols): C.cell_text(t.rows[0].cells[i], h, 8, True, WD_ALIGN_PARAGRAPH.CENTER)
    C.repeat_header(t.rows[0])
    prev_strand = None
    for row in content["rows"]:
        cells = t.add_row().cells
        C.no_split(t.rows[-1])
        if row.get("_break"):
            C.cell_text(cells[0], row["wk"], 8.5, True); m_ = cells[1].merge(cells[len(cols) - 1])
            C.cell_text(m_, row["substrand"], 9, True, WD_ALIGN_PARAGRAPH.CENTER); C.shade(m_, "E7E6E6") if hasattr(C, "shade") else None
            continue
        for i, (k, _) in enumerate(cols):
            v = row.get(k, "")
            if k == "substrand" and row.get("_unit_title"): v = f"{v}\n({row['_unit_title']})"      # sample: sub-strand with the lesson topic in brackets
            C.cell_text(cells[i], v, 7.5)
        prev_strand = row.get("strand")
    C.fixed(t, widths)
    d.save(path)
    return path
