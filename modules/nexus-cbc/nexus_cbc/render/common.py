import os, re
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

FONT = "Times New Roman"
STATUS_DRAFT = "DRAFT – AWAITING TEACHER REVIEW"


def new_doc(landscape=False, margin=1.5, font_size=11):
    d = Document()
    s = d.sections[0]
    if landscape:
        s.orientation = WD_ORIENT.LANDSCAPE; s.page_width, s.page_height = Cm(29.7), Cm(21.0)
    else:
        s.page_width, s.page_height = Cm(21.0), Cm(29.7)
    for m in ("left_margin", "right_margin", "top_margin", "bottom_margin"): setattr(s, m, Cm(margin))
    st = d.styles["Normal"]; st.font.name = FONT; st.font.size = Pt(font_size)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    st.paragraph_format.space_after = Pt(2); st.paragraph_format.space_before = Pt(0)
    return d


def header(d, school_name, logo, status, extra=""):
    sec = d.sections[0]
    hp = sec.header.paragraphs[0]; hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if logo and os.path.exists(logo):
        try: hp.add_run().add_picture(logo, height=Cm(1.4)); hp.add_run("  ")
        except Exception: pass
    r = hp.add_run((school_name or "").upper()); r.bold = True; r.font.size = Pt(13)
    p2 = sec.header.add_paragraph(); p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r2 = p2.add_run(status + (("  |  " + extra) if extra else "")); r2.bold = True; r2.font.size = Pt(8); r2.font.color.rgb = RGBColor(0xA0, 0x20, 0x20)


def borders(table, sz=4):
    tblPr = table._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for e in ("top", "left", "bottom", "right", "insideH", "insideV"):
        x = OxmlElement(f"w:{e}"); x.set(qn("w:val"), "single"); x.set(qn("w:sz"), str(sz)); x.set(qn("w:color"), "000000"); b.append(x)
    tblPr.append(b)


def fixed(table, widths_cm):
    table.autofit = False
    tblPr = table._tbl.tblPr
    for old in tblPr.findall(qn("w:tblLayout")): tblPr.remove(old)
    lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tblPr.append(lay)
    for old in tblPr.findall(qn("w:tblW")): tblPr.remove(old)
    w = OxmlElement("w:tblW"); w.set(qn("w:w"), str(int(sum(widths_cm) * 567))); w.set(qn("w:type"), "dxa"); tblPr.append(w)
    grid = table._tbl.tblGrid
    for gc, x in zip(grid.findall(qn("w:gridCol")), widths_cm): gc.set(qn("w:w"), str(int(x * 567)))
    for row in table.rows:
        for c, x in zip(row.cells, widths_cm): c.width = Cm(x)


def repeat_header(row):
    trPr = row._tr.get_or_add_trPr(); h = OxmlElement("w:tblHeader"); h.set(qn("w:val"), "true"); trPr.append(h)


def no_split(row):
    trPr = row._tr.get_or_add_trPr(); c = OxmlElement("w:cantSplit"); c.set(qn("w:val"), "true"); trPr.append(c)


def clean_outcome_label(text):
    """Remove cognitive-category labels from displayed learner outcomes."""
    return re.sub(r"^\s*(?:knowledge|skill|attitude)\s*:\s*", "", str(text or ""), flags=re.I).strip()


def cell_text(cell, text, size=9, bold=False, align=None):
    """Write text into a cell; '\n' = new paragraph; lines starting with '- ' become dash bullets."""
    cell.paragraphs[0].text = ""
    first = True
    for line in str(text or "").split("\n"):
        p = cell.paragraphs[0] if first else cell.add_paragraph()
        first = False
        p.paragraph_format.space_after = Pt(1)
        p.paragraph_format.line_spacing = 1.0
        if align: p.alignment = align
        r = p.add_run(line); r.font.size = Pt(size); r.bold = bold; r.font.name = FONT
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = tcPr.first_child_found_in("w:tcMar")
    if tcMar is None:
        tcMar = OxmlElement("w:tcMar"); tcPr.append(tcMar)
    for side in ("top", "start", "bottom", "end"):
        node = tcMar.find(qn(f"w:{side}"))
        if node is None:
            node = OxmlElement(f"w:{side}"); tcMar.append(node)
        node.set(qn("w:w"), "55"); node.set(qn("w:type"), "dxa")
    return cell


def heading(d, text, size=12, underline=False, space=6):
    p = d.add_paragraph(); p.paragraph_format.space_before = Pt(space); p.paragraph_format.keep_with_next = True
    r = p.add_run(text); r.bold = True; r.font.size = Pt(size); r.underline = underline
    return p


def para(d, text, size=12, bold=False, italic=False, indent=0):
    p = d.add_paragraph(); r = p.add_run(text); r.font.size = Pt(size); r.bold = bold; r.italic = italic
    if indent: p.paragraph_format.left_indent = Cm(indent)
    return p


def numbered(d, items, fmt="num", size=12):
    for i, t in enumerate(items, 1):
        lab = f"{i}." if fmt == "num" else f"{chr(96 + i)})"
        p = d.add_paragraph(); p.paragraph_format.left_indent = Cm(0.9); p.paragraph_format.first_line_indent = Cm(-0.6)
        r = p.add_run(f"{lab} {t}"); r.font.size = Pt(size)


def bullets(d, items, size=12, dash="-"):
    for t in items:
        p = d.add_paragraph(); p.paragraph_format.left_indent = Cm(0.9); p.paragraph_format.first_line_indent = Cm(-0.4)
        r = p.add_run(f"{dash} {t}"); r.font.size = Pt(size)


def blank_box(d, lines=6, width=17.5):
    t = d.add_table(rows=1, cols=1); borders(t); fixed(t, [width])
    c = t.rows[0].cells[0]
    for _ in range(lines - 1): c.add_paragraph("")
    return t


def shade(cell, fill="E7E6E6"):
    tcPr = cell._tc.get_or_add_tcPr(); sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), fill); tcPr.append(sh)
