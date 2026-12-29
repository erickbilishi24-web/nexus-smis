"""Synthetic second curriculum (NOT KICD content) used only to prove the engine is not hard-wired to Grade 7 Mathematics:
different grade, learning area, a single unnumbered inquiry question, free-text notes and a different lesson count."""
import os, subprocess
from docx import Document
from docx.shared import Cm


def make(out_dir):
    d = Document()
    for l in ("KENYA INSTITUTE OF CURRICULUM DEVELOPMENT", "JUNIOR SCHOOL CURRICULUM DESIGN", "TEST SCIENCE", "GRADE 5"):
        d.add_paragraph(l)
    d.add_page_break(); d.add_paragraph("First published 2023"); d.add_paragraph("Revised 2025"); d.add_page_break()
    for strand, code, name, n, slos, exps, kiq in [
        ("1.0 Living Things", "1.1", "Plants", 3, ["a) identify parts of a flowering plant in the environment", "b) draw and label a flowering plant", "c) appreciate plants in the environment"],
         ["observe plants in the school compound and name their parts", "draw and label a plant using locally available materials"], "Why are plants important?"),
        ("1.0 Living Things", "1.2", "Animals", 4, ["a) group animals using observable features", "b) describe how animals move", "c) record animal movements in a table", "d) value care for animals"],
         ["observe animals and group them", "watch videos of animal movement", "record observations in a table"], "1. How do we group animals?\n2. Why do animals move?")]:
        d.add_paragraph(f"Sub Strand: {name}")
        t = d.add_table(rows=2, cols=5); t.style = "Table Grid"
        for i, h in enumerate(["Strand", "Sub Strand", "Specific Learning Outcomes", "Suggested Learning Experiences", "Suggested key inquiry question(s)"]): t.rows[0].cells[i].text = h
        c = t.rows[1].cells
        c[0].text = strand; c[1].text = f"{code} {name}\n({n} lessons)"
        c[2].text = "By the end of the sub strand, the learner should be able to:\n" + "\n".join(slos)
        c[3].text = "The learner is guided to:\n" + "\n".join("● " + e for e in exps); c[4].text = kiq
        d.add_paragraph("Core Competencies to be developed:\n● Communication and collaboration: Speaking and listening as learners work in groups to observe plants.")
        d.add_paragraph("Values:\n● Responsibility as learners care for plants and animals.")
        d.add_paragraph("PCIs:\n● Environmental education as learners observe the school compound.")
        d.add_paragraph("Link to other subjects:\nAgriculture; as learners grow plants.")
        d.add_page_break()
    p = os.path.join(out_dir, "fixture.docx"); d.save(p)
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", out_dir, p], check=True, capture_output=True)
    os.rename(os.path.join(out_dir, "fixture.pdf"), os.path.join(out_dir, "GRADE 5 TEST SCIENCE.pdf"))
    return os.path.join(out_dir, "GRADE 5 TEST SCIENCE.pdf")
