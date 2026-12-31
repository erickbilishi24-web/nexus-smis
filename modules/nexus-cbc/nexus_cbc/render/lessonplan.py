from docx.shared import Pt, Cm
from . import common as C
from .. import config, units as U

F = 12


def build(content, path, layout=None):
    layout = layout or config.DEFAULT_LESSON_LAYOUT
    if layout == "sample": return build_sample(content, path)
    m = content["meta"]; L = content["lesson"]
    d = C.new_doc(margin=2.0, font_size=F)
    C.header(d, m.get("school_name"), m.get("logo_path"), content["status"], f"v{content.get('version', 1)}")
    t = d.add_table(rows=2, cols=6); C.borders(t)
    for i, h in enumerate(["SCHOOL", "GRADE", "LEARNING AREA", "DATE", "TIME", "ROLL"]): C.cell_text(t.rows[0].cells[i], h, 10, True)
    vals = [m.get("school_name", ""), m["grade"] + (f" ({m['class_name']})" if m.get("class_name") else ""), m["learning_area"].upper(), m.get("date") or "", m.get("time", ""), str(m.get("roll") or "")]
    for i, v in enumerate(vals): C.cell_text(t.rows[1].cells[i], v, 10)
    C.fixed(t, [3.4, 1.9, 3.8, 2.4, 3.2, 2.3])
    t2 = d.add_table(rows=2, cols=5); C.borders(t2)
    for i, h in enumerate(["TERM", "WEEK", "LESSON", "VENUE", "TEACHER"]): C.cell_text(t2.rows[0].cells[i], h, 10, True)
    for i, v in enumerate([str(m["term"]), str(m.get("week", "")), f"Lesson {m['unit_seq']} of {m['unit_total']}", m.get("venue", ""), m.get("teacher", "")]): C.cell_text(t2.rows[1].cells[i], v, 10)
    C.fixed(t2, [2.0, 2.0, 3.0, 4.0, 6.0])
    d.add_paragraph()
    for lab, val in (("STRAND", m["strand"]), ("SUB STRAND", m["substrand"]), ("LESSON TITLE", L["title"])):
        p = d.add_paragraph(); r = p.add_run(f"{lab}: "); r.bold = True; r.font.size = Pt(F); r2 = p.add_run(val); r2.font.size = Pt(F)
    p = d.add_paragraph(); r = p.add_run("SPECIFIC LEARNING OUTCOMES: "); r.bold = True
    p.add_run("By the end of the lesson, the learner should be able to:")
    C.numbered(d, [C.clean_outcome_label(x) for x in L["outcomes"]], "alpha", F)
    C.heading(d, "KEY INQUIRY QUESTION (S)", F)
    C.numbered(d, L["kiq"] or [U.inquiry_for({"title": L.get("title", "the lesson"), "focus": m.get("substrand") or L.get("title", "the lesson")}, {"name": m.get("learning_area", "")})], "alpha", F)
    C.heading(d, "LEARNING RESOURCES", F)
    if m.get("textbook_ref"): C.para(d, m["textbook_ref"], F)
    C.para(d, ", ".join(L["resources"]), F)
    C.heading(d, "ORGANISATION OF LEARNING", F); C.para(d, L["organisation"], F)
    C.heading(d, "INTRODUCTION", F); [C.para(d, x, F) for x in L["introduction"]]
    C.heading(d, "LESSON DEVELOPMENT", F)
    for name, lines in L["steps"]:
        C.heading(d, name, F, space=4)
        for x in lines: C.para(d, x, F)
    if L.get("integration"):
        C.heading(d, "INTEGRATION OF COMPETENCIES, VALUES AND PCIs", F, space=4)
        C.bullets(d, L["integration"], F)
    C.heading(d, "CONCLUSION:", F); [C.para(d, x, F) for x in L["conclusion"]]
    C.heading(d, "EXTENDED ACTIVITIES:", F); [C.para(d, x, F) for x in L["extended"]]
    C.heading(d, "REFLECTION ON THE LESSON:", F)
    C.blank_box(d, 7, 17.0)
    d.save(path); return path


def build_sample(content, path):
    """Layout of the client's sample (Grade 7 Visual Arts lesson plans): one header table, then plain headed sections."""
    m = content["meta"]; L = content["lesson"]
    d = C.new_doc(margin=2.5, font_size=F)
    C.header(d, m.get("school_name"), m.get("logo_path"), content["status"], f"v{content.get('version', 1)}")
    t = d.add_table(rows=2, cols=6); C.borders(t)
    for i, h in enumerate(["SCHOOL", "GRADE", "LEARNING AREA", "DATE", "TIME", "ROLL"]): C.cell_text(t.rows[0].cells[i], h, 10, True)
    vals = [m.get("school_name", ""), m["grade"], m["learning_area"].upper(), m.get("date") or "", m.get("time", ""), str(m.get("roll") or "")]
    for i, v in enumerate(vals): C.cell_text(t.rows[1].cells[i], v, 10)
    C.fixed(t, [3.2, 1.7, 3.6, 2.4, 3.0, 2.1])
    d.add_paragraph()

    def lab(label, val=""):
        p = d.add_paragraph(); r = p.add_run(label); r.bold = True; r.font.size = Pt(F)
        if val: r2 = p.add_run(val); r2.font.size = Pt(F)
    lab("STRAND: ", m["strand"].upper()); lab("SUB STRAND: ", f"{m['substrand']} ({L['title']})")
    lab("SPECIFIC LEARNING OUTCOMES: ", "by the end of the lesson, the learner should be able to:")
    for l, x in zip("abc", L["outcomes"]): C.para(d, f"{l}) {C.clean_outcome_label(x)}", F)
    lab("KEY INQUIRY QUESTION (S)")
    for x in L["kiq"] or [U.inquiry_for({"title": L.get("title", "the lesson"), "focus": m.get("substrand") or L.get("title", "the lesson")}, {"name": m.get("learning_area", "")})]: C.para(d, x, F)
    lab("LEARNING RESOURCES")
    if m.get("textbook_ref"): C.para(d, m["textbook_ref"], F)
    C.para(d, ", ".join(L["resources"]), F)
    lab("ORGANISATION OF LEARNING"); C.para(d, L["organisation"], F)
    lab("INTRODUCTION"); [C.para(d, x, F) for x in L["introduction"]]
    lab("LESSON DEVELOPMENT")
    for i, (_, lines) in enumerate(L["steps"], 1):
        lab(f"STEP {i}")
        for x in lines: C.para(d, x, F)
    lab("CONCLUSION:"); [C.para(d, x, F) for x in L["conclusion"]]
    lab("EXTENDED ACTIVITIES:"); [C.para(d, x, F) for x in L["extended"]]
    for x in L.get("integration") or []: C.para(d, x.lstrip("- "), F)          # sample closes the extension with the integration lines
    lab("REFLECTION ON THE LESSON:")
    C.blank_box(d, 7, 16.0)
    d.save(path); return path
