from docx.shared import Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from . import common as C

SRC = {"scheme": "From the approved scheme of work (planned)", "teacher": "Teacher-provided", "scheme+teacher": "Scheme of work and teacher",
       "ai_suggestion": "AI SUGGESTION - not a record of events", "blank": "To be completed by the teacher"}


def _head(d, c, title):
    m = c["meta"]
    C.header(d, m.get("school_name"), m.get("logo_path"), c["status"], f"v{c.get('version', 1)}")
    p = d.add_paragraph(); r = p.add_run(title); r.bold = True; r.font.size = Pt(14)
    C.para(d, f"Teacher: {m.get('teacher','')}   |   Grade {m['grade']}   |   {m['learning_area']}   |   Term {m['term']}, {m['year']}" + (f"   |   Class: {m['class_name']}" if m.get("class_name") else ""), 10)


def paper(c, path, part="learner"):
    """part = learner (paper only) | teacher (marking scheme, rubric, checklist, matrix, feedback guide)."""
    m, P, T = c["meta"], c["paper"], c["teacher"]; d = C.new_doc(margin=2.0, font_size=11)
    label = "ASSIGNMENT" if c["kind"] == "assignment" else "ASSESSMENT"
    if part == "teacher":
        _head(d, c, f"{label} - TEACHER'S MARKING GUIDE (CONFIDENTIAL)  |  {P['title']}")
        C.para(d, f"Total marks: {m['total_marks']}.  Curriculum version: {m.get('curriculum_version') or ''} (record {m.get('curriculum_doc_id')}).", 10, italic=True)
        C.heading(d, "1. Marking scheme", 12)
        t = d.add_table(rows=1, cols=4); C.borders(t)
        for i, h in enumerate(["Q", "Marking points", "Marks", "Source (curriculum)"]): C.cell_text(t.rows[0].cells[i], h, 9, True)
        for q in T["marking_scheme"]:
            r = t.add_row().cells
            C.cell_text(r[0], str(q["no"]), 9); C.cell_text(r[1], "\n".join(f"- {x['point']} ({x['marks']})" for x in q["criteria"]), 9)
            C.cell_text(r[2], str(q["marks"]), 9); C.cell_text(r[3], q["source"], 8)
        r = t.add_row().cells; C.cell_text(r[1], "TOTAL", 9, True); C.cell_text(r[2], str(sum(q["marks"] for q in T["marking_scheme"])), 9, True)
        C.fixed(t, [1.0, 9.0, 1.4, 4.6])
        C.heading(d, "2. Marking guidance", 12); C.bullets(d, T["guidance"], 10)
        if T.get("rubric"):
            C.heading(d, "3. Scoring rubric (official KICD indicators)", 12)
            t = d.add_table(rows=1, cols=5); C.borders(t)
            for i, h in enumerate(["Indicator"] + T["rubric_levels"]): C.cell_text(t.rows[0].cells[i], h, 8, True)
            for x in T["rubric"]:
                r = t.add_row().cells
                for i, v in enumerate([x["indicator"], x["exceeds"], x["meets"], x["approaches"], x["below"]]): C.cell_text(r[i], v, 8)
            C.fixed(t, [3.0, 3.5, 3.5, 3.5, 3.5])
        if T.get("checklist"):
            C.heading(d, "4. Observation checklist", 12)
            t = d.add_table(rows=1, cols=4); C.borders(t)
            for i, h in enumerate(["Task / outcome", "Lesson", "Achieved", "Not yet"]): C.cell_text(t.rows[0].cells[i], h, 9, True)
            for x in T["checklist"]:
                r = t.add_row().cells
                for i, v in enumerate([x["outcome"], x["unit"], "", ""]): C.cell_text(r[i], v, 9)
            C.fixed(t, [9.0, 4.0, 2.0, 2.0])
        if T.get("competency_matrix"):
            C.heading(d, "5. Competency assessment matrix", 12)
            t = d.add_table(rows=1, cols=6); C.borders(t)
            for i, h in enumerate(["Competency (from the design)", "Questions", "EE", "ME", "AE", "BE"]): C.cell_text(t.rows[0].cells[i], h, 9, True)
            for x in T["competency_matrix"]:
                r = t.add_row().cells
                for i, v in enumerate([x["competency"], ", ".join(map(str, x["questions"])), "", "", "", ""]): C.cell_text(r[i], v, 9)
            C.fixed(t, [7.0, 3.0, 1.5, 1.5, 1.5, 1.5])
        if T.get("feedback_guide"): C.heading(d, "6. Teacher feedback guide", 12); C.bullets(d, T["feedback_guide"], 10)
        d.save(path); return path
    _head(d, c, f"{label}: {P['title']}")
    C.para(d, f"Name: ______________________   Adm No: ________   Class: ____________" + (f"   Date: {m['date']}" if m.get("date") else ""), 10)
    C.para(d, f"Total marks: {m['total_marks']}" + (f"      Time: {m['duration']}" if m.get("duration") else ""), 11, bold=True)
    C.heading(d, "Instructions", 12); C.bullets(d, P["instructions"], 10)
    for q in P["questions"]:
        p = d.add_paragraph(); r = p.add_run(f"{q['no']}.  "); r.bold = True
        p.add_run(q["text"]); rr = p.add_run(f"   ({q['marks']} mark{'s' if q['marks'] != 1 else ''})"); rr.bold = True
        C.blank_box(d, 3, 16.0)
    C.para(d, f"TOTAL ____ / {m['total_marks']}", 11, bold=True)
    d.save(path); return path


def journal_entry(c, path):
    m = c["meta"]; d = C.new_doc(margin=2.0, font_size=11)
    _head(d, c, f"PROFESSIONAL JOURNAL - {m['entry_type'].upper()}")
    C.para(d, "Teacher-provided text, scheme-of-work content and AI suggestions are labelled separately. The system does not write classroom events, learner results or challenges.", 9, italic=True)
    for i, s in enumerate(c["sections"], 1):
        C.heading(d, f"{i}. {s['heading']}", 12)
        p = d.add_paragraph(); r = p.add_run("[" + SRC.get(s["source"], s["source"]) + "]"); r.italic = True; r.font.size = Pt(8)
        for x in s["lines"]: C.para(d, x, 11, italic=(s["source"] == "ai_suggestion"))
        if s["source"] == "blank": C.blank_box(d, 3, 16.0)
    C.para(d, "Teacher's signature: ____________________   Date: ____________", 10)
    d.save(path); return path
