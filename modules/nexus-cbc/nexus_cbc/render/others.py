from docx.shared import Pt
from . import common as C


def _meta(d, content, title):
    m = content["meta"]
    C.header(d, m.get("school_name"), m.get("logo_path"), content["status"], f"v{content.get('version', 1)}")
    p = d.add_paragraph(); r = p.add_run(title); r.bold = True; r.font.size = Pt(14)
    C.para(d, f"Grade {m['grade']}  |  {m['learning_area']}  |  Term {m['term']}  |  {m['year']}  |  Teacher: {m.get('teacher','')}", 10)


def notes(content, path):
    d = C.new_doc(margin=2.0, font_size=11); m = content["meta"]; N = content["notes"]
    _meta(d, content, "LESSON NOTES: " + N["title"])
    C.para(d, f"Strand: {m['strand']}   |   Sub-strand: {m['substrand']}   |   Lesson {m['unit_seq']} of {m['unit_total']}", 10)
    if N["generator"] == "outline":
        C.para(d, "OUTLINE ONLY - the AI content service was not available. Add explanations and worked examples, or regenerate when the service is connected.", 10, bold=True)
    C.heading(d, "Lesson outcomes", 12); C.numbered(d, N["outcomes"], "alpha", 11)
    if N.get("kiq"): C.heading(d, "Key inquiry question", 12); C.bullets(d, N["kiq"], 11)
    if N["generator"] == "llm":
        for s in N["sections"]:
            C.heading(d, s["heading"], 12)
            for p in s.get("paragraphs", []): C.para(d, p, 11)
            for i, w in enumerate(s.get("worked_examples", []), 1):
                C.para(d, f"Example {i}: {w['question']}", 11, bold=True); C.para(d, "Solution: " + w["solution"], 11, indent=0.6)
        if N.get("key_terms"):
            C.heading(d, "Key terms", 12)
            for k in N["key_terms"]: C.para(d, f"{k['term']}: {k['meaning']}", 11)
        if N.get("practice"):
            C.heading(d, "Practice questions", 12)
            for i, q in enumerate(N["practice"], 1): C.para(d, f"{i}. {q['question']}   (Answer: {q['answer']})", 11)
    else:
        C.heading(d, "Key terms to teach", 12); C.para(d, ", ".join(N["key_terms"]), 11)
        C.heading(d, "Activities to explain and demonstrate (from the official learning experiences)", 12); C.bullets(d, N["activities"], 11)
    d.save(path); return path


def records(content, path):
    d = C.new_doc(landscape=True, margin=1.2, font_size=10); _meta(d, content, "RECORDS OF WORK")
    heads = ["Date taught", "Week", "Lesson", "Strand", "Sub-strand", "Specific content covered", "Reference / resources", "Remarks"]
    w = [2.6, 1.3, 1.5, 3.0, 3.6, 7.0, 5.0, 3.2]
    t = d.add_table(rows=1, cols=len(heads)); C.borders(t)
    for i, h in enumerate(heads): C.cell_text(t.rows[0].cells[i], h, 9, True)
    C.repeat_header(t.rows[0])
    for r in content["rows"]:
        c = t.add_row().cells
        for i, v in enumerate(["", r["wk"], r["lsn"], r["strand"], r["substrand"], r["content"], r["reference"], ""]): C.cell_text(c[i], v, 8.5)
    C.fixed(t, w)
    C.para(d, "Date taught and Remarks are completed by the teacher. A lesson is not marked as taught automatically.", 9, italic=True)
    d.save(path); return path


def assessment(content, path):
    d = C.new_doc(margin=2.0, font_size=11); m = content["meta"]; A = content["assessment"]
    _meta(d, content, "FORMATIVE ASSESSMENT TOOLS: " + content["unit_title"])
    C.heading(d, "1. Oral questions", 12); C.numbered(d, A["oral"], "num", 11)
    C.heading(d, "2. Written exercise", 12); C.numbered(d, A["written"], "num", 11)
    C.heading(d, "3. Practical activity", 12); C.bullets(d, A["practical"], 11)
    C.heading(d, "4. Observation checklist", 12)
    t = d.add_table(rows=1, cols=5); C.borders(t)
    for i, h in enumerate(["Outcome type", "Outcome", "Achieved", "Partly", "Not yet"]): C.cell_text(t.rows[0].cells[i], h, 9, True)
    for k, v in A["checklist"]:
        c = t.add_row().cells
        for i, x in enumerate([k, v, "", "", ""]): C.cell_text(c[i], x, 9)
    C.fixed(t, [2.6, 8.4, 2.0, 2.0, 2.0])
    C.heading(d, "5. Rubric (official KICD indicators)", 12)
    if A["rubric"]:
        t = d.add_table(rows=1, cols=5); C.borders(t)
        for i, h in enumerate(["Indicator", "Exceeds Expectations", "Meets Expectations", "Approaches Expectations", "Below Expectations"]): C.cell_text(t.rows[0].cells[i], h, 8, True)
        for r in A["rubric"]:
            c = t.add_row().cells
            for i, x in enumerate([r["indicator"], r["exceeds"], r["meets"], r["approaches"], r["below"]]): C.cell_text(c[i], x, 8)
        C.fixed(t, [3.0, 3.5, 3.5, 3.5, 3.5])
    else: C.para(d, "No official rubric row matched this lesson.", 10, italic=True)
    C.heading(d, "6. Exit ticket", 12); C.bullets(d, A["exit_ticket"], 11)
    C.heading(d, "7. Marking guidance", 12); C.bullets(d, A["marking"], 11)
    C.para(d, A["note"], 9, italic=True)
    d.save(path); return path


def progress(content, path):
    d = C.new_doc(landscape=True, margin=1.2, font_size=10); _meta(d, content, "LEARNER PROGRESS RECORD: " + content["unit_title"])
    heads = ["Adm No", "Learner", "Intended outcome", "Assessment activity", "Evidence of learning", "Achievement (EE/ME/AE/BE)", "Teacher remarks", "Follow-up support"]
    w = [1.8, 4.2, 4.5, 3.4, 3.2, 2.6, 3.4, 3.0]
    t = d.add_table(rows=1, cols=len(heads)); C.borders(t)
    for i, h in enumerate(heads): C.cell_text(t.rows[0].cells[i], h, 8.5, True)
    C.repeat_header(t.rows[0])
    for L in content["learners"] or [{"adm": "", "name": ""}] * 5:
        c = t.add_row().cells
        for i, x in enumerate([L["adm"], L["name"], content["outcome"], content["activity"], "", "", "", ""]): C.cell_text(c[i], x, 8)
    C.fixed(t, w)
    C.para(d, "Learners are read from the existing NEXUS SMIS class list; no separate learner profile is created.", 9, italic=True)
    d.save(path); return path


def _parts(d, parts, numbered=True):
    for i, (h, items) in enumerate(parts.items(), 1):
        C.heading(d, f"{i}. {h}", 12); C.numbered(d, items, "num", 11) if numbered and len(items) > 1 else C.bullets(d, items, 11)


def _rubric(d, rub, title="Rubric (official KICD indicators)"):
    C.heading(d, title, 12)
    if not rub: C.para(d, "No official rubric row matched this topic.", 10, italic=True); return
    t = d.add_table(rows=1, cols=5); C.borders(t)
    for i, h in enumerate(["Indicator", "Exceeds Expectations", "Meets Expectations", "Approaches Expectations", "Below Expectations"]): C.cell_text(t.rows[0].cells[i], h, 8, True)
    for r in rub:
        c = t.add_row().cells
        for i, x in enumerate([r["indicator"], r["exceeds"], r["meets"], r["approaches"], r["below"]]): C.cell_text(c[i], x, 8)
    C.fixed(t, [3.0, 3.5, 3.5, 3.5, 3.5])


def assignment(content, path):
    d = C.new_doc(margin=2.0, font_size=11); m = content["meta"]
    _meta(d, content, "ASSIGNMENT: " + m["substrand"])
    t = d.add_table(rows=2, cols=4); C.borders(t)
    for i, h in enumerate(["Learner name", "Adm No", "Date given", "Date due"]): C.cell_text(t.rows[0].cells[i], h, 9, True)
    C.fixed(t, [6.0, 3.0, 4.0, 4.0])
    _parts(d, content["parts"]); _rubric(d, content.get("rubric"))
    C.heading(d, "Score and teacher comment", 12); C.blank_box(d, 4)
    d.save(path); return path


def topic_assessment(content, path):
    d = C.new_doc(margin=2.0, font_size=11); m = content["meta"]
    _meta(d, content, "ASSESSMENT: " + m["substrand"])
    t = d.add_table(rows=2, cols=4); C.borders(t)
    for i, h in enumerate(["Learner name", "Adm No", "Date", "Marks / Level"]): C.cell_text(t.rows[0].cells[i], h, 9, True)
    C.fixed(t, [6.0, 3.0, 4.0, 4.0])
    _parts(d, content["parts"]); _rubric(d, content.get("rubric"))
    d.save(path); return path


def journal(content, path):
    d = C.new_doc(landscape=True, margin=1.2, font_size=10); _meta(d, content, "PROFESSIONAL JOURNAL")
    heads = ["Date", "Week", "Lesson", "Sub-strand", "Lesson taught", "What went well", "Challenges", "Learner response", "Action to take"]
    w = [2.0, 1.2, 1.7, 3.4, 5.2, 3.6, 3.4, 3.4, 3.4]
    t = d.add_table(rows=1, cols=len(heads)); C.borders(t)
    for i, h in enumerate(heads): C.cell_text(t.rows[0].cells[i], h, 9, True)
    C.repeat_header(t.rows[0])
    for r in content["rows"]:
        c = t.add_row().cells
        for i, v in enumerate([r["date"], r["wk"], r["lsn"], r["substrand"], r["lesson_taught"], r["what_went_well"], r["challenges"], r["learner_response"], r["action_to_take"]]): C.cell_text(c[i], v, 8.5)
    C.fixed(t, w)
    C.heading(d, "End-of-term reflection", 12)
    for p in content.get("prompts", []): C.para(d, p, 10, bold=True); C.blank_box(d, 3, 25)
    C.heading(d, "Professional development log", 12)
    t = d.add_table(rows=1, cols=4); C.borders(t)
    for i, h in enumerate(["Date", "Activity / training", "Key learning", "How I will apply it"]): C.cell_text(t.rows[0].cells[i], h, 9, True)
    for _ in range(3): t.add_row()
    C.fixed(t, [3, 7, 7, 7.5])
    C.para(d, "Reflection fields are left blank for the teacher; the system does not write reflections.", 9, italic=True)
    d.save(path); return path
