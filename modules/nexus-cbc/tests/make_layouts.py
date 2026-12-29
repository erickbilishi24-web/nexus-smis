"""Synthetic designs in layouts that differ from the Grade 7 Maths design (content is invented test text, NOT KICD)."""
import os, subprocess, shutil, tempfile
from docx import Document
from docx.shared import Cm

CONTENT = [  # (strand, code, name, lessons, slos, experiences, kiqs)
    ("1.0 Living Things", "1.1", "Plants", 3, ["identify parts of a flowering plant in the environment", "draw and label a flowering plant", "appreciate plants in the environment"],
     ["observe plants in the school compound and name their parts", "draw and label a plant using locally available materials"], ["Why are plants important?"]),
    ("1.0 Living Things", "1.2", "Animals", 4, ["group animals using observable features", "describe how animals move", "record animal movements in a table", "value care for animals"],
     ["observe animals and group them", "watch videos of animal movement", "record observations in a table"], ["How do we group animals?", "Why do animals move?"]),
    ("2.0 Materials", "2.1", "Soil", 5, ["name types of soil", "test water retention of soils", "appreciate the importance of soil"],
     ["collect samples of soil and name them", "pour water through soil samples and compare"], ["What is soil made of?"]),
]


def _doc(front):
    d = Document()
    for l in front: d.add_paragraph(l)
    d.add_page_break(); return d


def _pdf(d, out_dir, name):
    p = os.path.join(out_dir, name + ".docx"); d.save(p)
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", out_dir, p], check=True, capture_output=True)
    return os.path.join(out_dir, name + ".pdf")


def spacer_two_row_header(out_dir):
    """Two-row header, empty spacer columns, outcomes unlettered, lesson count in the sub-strand cell."""
    d = _doc(["MINISTRY OF EDUCATION", "TEST SCIENCE", "GRADE 6 CURRICULUM DESIGN"])
    t = d.add_table(rows=3 + len(CONTENT), cols=9); t.style = "Table Grid"
    h1 = ["Strand", "Sub Strand", "", "Specific Learning", "", "Suggested Learning Experiences", "", "Key Inquiry", ""]
    h2 = ["", "", "", "Outcomes", "", "", "", "Question (S)", ""]
    for i, (a, b) in enumerate(zip(h1, h2)): t.rows[0].cells[i].text = a; t.rows[1].cells[i].text = b
    for r, (st, code, nm, n, slos, exps, kiq) in enumerate(CONTENT, start=2):
        c = t.rows[r].cells
        c[0].text = st; c[1].text = f"{code} {nm} ({n} lessons)"
        c[3].text = "By the end of the sub strand, the learner should be able to:\n" + "\n".join(f"{chr(97+i)}) {x}" for i, x in enumerate(slos))
        c[5].text = "Learners are guided to:\n" + "\n".join("● " + e for e in exps); c[7].text = "\n".join(f"{i+1}. {q}" for i, q in enumerate(kiq))
    return _pdf(d, out_dir, "GRADE 6 TEST SCIENCE two row header")


def unnumbered_extra_column(out_dir):
    """No numbering at all; lesson count is 'N lessons' after the name; extra Assessment column that must be ignored."""
    d = _doc(["TEST ARTS", "GRADE 8", "CURRICULUM DESIGN"])
    t = d.add_table(rows=1 + len(CONTENT), cols=6); t.style = "Table Grid"
    for i, h in enumerate(["Strand", "Sub strand", "Specific learning outcomes", "Learning experiences", "Key inquiry questions", "Suggested assessment"]): t.rows[0].cells[i].text = h
    for r, (st, code, nm, n, slos, exps, kiq) in enumerate(CONTENT, start=1):
        c = t.rows[r].cells; c[0].text = st.split(" ", 1)[1]; c[1].text = f"{nm} {n} lessons"
        c[2].text = "By the end of the sub strand, the learner should be able to:\n" + "\n".join(f"{chr(97+i)}) {x}" for i, x in enumerate(slos))
        c[3].text = "The learner is guided to:\n" + "\n".join("● " + e for e in exps); c[4].text = "\n".join(f"{i+1}. {q}" for i, q in enumerate(kiq)); c[5].text = "Oral questions, observation"
    return _pdf(d, out_dir, "GRADE 8 TEST ARTS unnumbered")


def swahili(out_dir):
    d = _doc(["MTAALA", "KISWAHILI TEST", "DARAJA LA 4"])
    t = d.add_table(rows=1 + len(CONTENT), cols=5); t.style = "Table Grid"
    for i, h in enumerate(["Mada", "Mada Ndogo", "Matokeo Maalum Yanayotarajiwa", "Shughuli za Kujifunza Zinazopendekezwa", "Maswali Dadisi"]): t.rows[0].cells[i].text = h
    for r, (st, code, nm, n, slos, exps, kiq) in enumerate(CONTENT, start=1):
        c = t.rows[r].cells; c[0].text = st; c[1].text = f"{code} {nm} (Vipindi {n})"
        c[2].text = "Kufikia mwisho wa mada ndogo, mwanafunzi aweze:\n" + "\n".join(f"{chr(97+i)}) {x}" for i, x in enumerate(slos))
        c[3].text = "Mwanafunzi aelekezwe:\n" + "\n".join("● " + e for e in exps); c[4].text = "\n".join(f"{i+1}. {q}" for i, q in enumerate(kiq))
    return _pdf(d, out_dir, "DARAJA 4 KISWAHILI TEST")


def wide_landscape(out_dir):
    """Landscape, wide columns (what a real KICD page looks like) - used for the scanned-PDF test."""
    from docx.enum.section import WD_ORIENT
    d = _doc(["MINISTRY OF EDUCATION", "TEST SCIENCE", "GRADE 6 CURRICULUM DESIGN"])
    sec = d.sections[0]; sec.orientation = WD_ORIENT.LANDSCAPE; sec.page_width, sec.page_height = sec.page_height, sec.page_width
    sec.left_margin = sec.right_margin = Cm(1.5)
    t = d.add_table(rows=1 + len(CONTENT), cols=5); t.style = "Table Grid"; t.autofit = False
    W = [Cm(3.2), Cm(3.6), Cm(7.5), Cm(7.5), Cm(4.4)]
    for i, h in enumerate(["Strand", "Sub strand", "Specific Learning Outcomes", "Suggested Learning Experiences", "Key Inquiry Question(s)"]): t.rows[0].cells[i].text = h
    for r, (st, code, nm, n, slos, exps, kiq) in enumerate(CONTENT, start=1):
        c = t.rows[r].cells; c[0].text = st; c[1].text = f"{code} {nm} ({n} lessons)"
        c[2].text = "By the end of the sub strand, the learner should be able to:\n" + "\n".join(f"{chr(97+i)}) {x}" for i, x in enumerate(slos))
        c[3].text = "The learner is guided to:\n" + "\n".join("● " + e for e in exps); c[4].text = "\n".join(f"{i+1}. {q}" for i, q in enumerate(kiq))
    for row in t.rows:
        for w, cell in zip(W, row.cells): cell.width = w
    return _pdf(d, out_dir, "GRADE 6 TEST SCIENCE wide")


def scanned(pdf, out_dir):
    """Turn a text PDF into an image-only (scanned) PDF."""
    from PIL import Image
    tmp = tempfile.mkdtemp(); subprocess.run(["pdftoppm", "-r", "300", "-png", pdf, os.path.join(tmp, "p")], check=True)
    imgs = [Image.open(os.path.join(tmp, f)).convert("L") for f in sorted(os.listdir(tmp))]
    out = os.path.join(out_dir, "SCANNED " + os.path.basename(pdf)); imgs[0].save(out, save_all=True, append_images=imgs[1:], resolution=300)
    shutil.rmtree(tmp); return out
