"""Curriculum design extraction: KICD PDF -> structured records (layout-aware, no invented content).

Approach: walk pages in reading order; classify every table ROW (not whole tables) because KICD tables
break across pages and notes/rubrics are sometimes inside tables and sometimes free text.
Original wording is kept in raw_text; light normalisation goes into text. Anything doubtful becomes a
review flag - nothing is silently filled in.
"""
import re, difflib
import pdfplumber

BULLETS = "●•▪◦✔✓■"
NOTE_HEAD = re.compile(r"^\s*(Core\s+Competenc|Values?\b|Pertinent\s+and\s+contemporary|PCIs?\b|Link\s*s?\s+to\s+other)", re.I)
FOOTER = re.compile(r"(Property of the Government|Not for Sale|^\s*Page\s*\|)", re.I)
PAGE_NO = re.compile(r"Page\s*\|\s*([0-9ivxIVX]+)")
CODE = re.compile(r"^\s*(\d+\.\d+)\b")
LESSONS = re.compile(r"\(\s*(\d+)\s*lessons?\s*\)", re.I)
ATTITUDE = re.compile(r"^\s*(appreciat|reflect|recogni[sz]e|promote|value|enjoy|show\s+interest|develop\s+interest|embrace|demonstrate\s+(?:a\s+)?(?:sense|positive))", re.I)


def tidy(s):
    s = (s or "").replace("\u00a0", " ")
    s = re.sub(r"(?<=\w)-\s*\n\s*(?=[a-z])", "-", s)          # hyphen line-break
    s = re.sub(r"\s*\n\s*", " ", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def norm_math(s, fix_degrees):
    """Repair symbols lost in text extraction. Returns (text, changed)."""
    o = s
    s = re.sub(r"\b(c?m|km)([23])\b", lambda m: m.group(1) + ("²" if m.group(2) == "2" else "³"), s)
    if fix_degrees:
        s = re.sub(r"\b(30|45|60|75|90|105|120|135|150)0\b(?!\.)", r"\1°", s)
        s = re.sub(r"\b7\.50\b", "7.5°", s)
    return s, s != o


PUA_BULLET = re.compile("[\uf0a7\uf0b7\uf0d8\uf076\uf0fc]")


def cells_of(row):
    return [PUA_BULLET.sub("●", (c or "")) for c in row]


class Parsed:
    def __init__(self):
        self.meta = {}
        self.strands = {}          # number -> name
        self.subs = []             # list of dict
        self.rubrics = []          # list of dict
        self.appendix = []         # list of dict
        self.flags = []            # (severity, code, message, page, sub_code)


def read_cover(pdf, file_name):
    txt = (pdf.pages[0].extract_text() or "")
    lines = [l.strip() for l in txt.splitlines() if l.strip()]
    grade = None
    m = re.search(r"\b(GRADE\s*(\d{1,2})|PP\s*([12])|PRE[- ]?PRIMARY\s*([12]))\b", txt, re.I)
    if m:
        grade = ("PP" + (m.group(3) or m.group(4))) if (m.group(3) or m.group(4)) else m.group(2)
    if not grade:
        f = re.search(r"grade[\s._-]*(\d{1,2})", file_name, re.I) or re.search(r"\b(PP[12])\b", file_name, re.I)
        grade = f.group(1).upper() if f else None
    area = None
    for i, l in enumerate(lines):
        if re.search(r"curriculum design|CURRICULUM DESIGNS?", l, re.I) and i + 1 < len(lines):
            area = lines[i + 1]
            break
    if not area:
        stem = re.sub(r"(?i)grade[\s._-]*\d+|\.pdf$|curriculum|design|[_.-]+", " ", file_name).strip()
        area = stem.title() or None
    area = re.sub(r"\s+", " ", area).title() if area else None
    pub = re.search(r"Revised\s+(\d{4})", " ".join((pdf.pages[1].extract_text() or "").split()) if len(pdf.pages) > 1 else "", re.I)
    first = re.search(r"First published\s+(\d{4})", (pdf.pages[1].extract_text() or "") if len(pdf.pages) > 1 else "", re.I)
    ver = None
    if first or pub:
        ver = (first.group(1) if first else "?") + (f" / Rev. {pub.group(1)}" if pub else "")
    return grade, area, ver


def source_metadata(pdf):
    """Read only explicit source metadata used for allocation/review gates.

    This deliberately returns None when OCR/text is insufficient; callers must not guess.
    """
    pages = [(p.extract_text() or "") for p in pdf.pages]
    joined = "\n".join(pages)
    weekly = None
    for rx in (r"(\d+)\s+lessons?\s+(?:per|a)\s+week", r"lessons?\s+(?:per|a)\s+week\s*[:=-]?\s*(\d+)"):
        m = re.search(rx, joined, re.I)
        if m:
            weekly = int(m.group(1)); break
    summary = next((p for p in pages if re.search(r"SUMMARY\s+STRANDS?\s+AND\s+SUB[- ]STRANDS?", p, re.I)), "")
    codes = re.findall(r"(?m)^\s*(\d+\.\d+(?:\.\d+)?)\s+[A-Za-z]", summary)
    return {"weekly_lessons": weekly, "summary_sub_strands": len(set(codes)) if codes else None}


def page_items(page):
    """Yield ('row', top, cells) and ('line', top, text) in reading order, plus printed page number."""
    tables = page.find_tables()
    bboxes = [t.bbox for t in tables]
    items = []
    for t in tables:
        top = t.bbox[1]
        try:
            rows = t.extract()
        except Exception:
            rows = []
        # per-row top using t.rows if available
        for i, r in enumerate(rows):
            try:
                rt = t.rows[i].bbox[1]
            except Exception:
                rt = top + i * 0.01
            items.append(("row", rt, cells_of(r)))

    def outside(obj):
        x0, t0, x1, b0 = obj["x0"], obj["top"], obj["x1"], obj["bottom"]
        for (a, b, c, d) in bboxes:
            if x0 >= a - 1 and x1 <= c + 1 and t0 >= b - 1 and b0 <= d + 1:
                return False
        return True
    try:
        filt = page.filter(outside)
        for ln in filt.extract_text_lines():
            items.append(("line", ln["top"], PUA_BULLET.sub("●", ln["text"])))
    except Exception:
        pass
    items.sort(key=lambda x: x[1])
    full = page.extract_text() or ""
    pn = PAGE_NO.search(full)
    return items, (pn.group(1) if pn else None)


def parse_pdf(path, file_name=None):
    P = Parsed()
    file_name = file_name or path.split("/")[-1]
    with pdfplumber.open(path) as pdf:
        P.meta["pages"] = len(pdf.pages)
        grade, area, ver = read_cover(pdf, file_name)
        P.meta.update(grade=grade, learning_area=area, version=ver)
        P.meta.update(source_metadata(pdf))
        if not grade: P.flags.append(("error", "grade_unknown", "Grade could not be read from cover or file name", 1, None))
        if not area: P.flags.append(("error", "area_unknown", "Learning area could not be read", 1, None))
        fix_deg = bool(area and re.search(r"math", area, re.I))
        mode = "front"
        cur = None
        notes_buf = []
        last_sub_for_rubric = None
        cur_strand = None
        rub_hdr_seen = False
        for pi, page in enumerate(pdf.pages, start=1):
            items, printed = page_items(page)
            for kind, top, val in items:
                if kind == "line":
                    t = val.strip()
                    if not t or FOOTER.search(t): continue
                    if re.match(r"^STRAND\s+\d+(\.\d+)?\s*:", t, re.I):
                        if mode in ("main", "notes", "rubric"): mode = "between"
                        continue
                    if re.match(r"^Sub[\s-]*Strand\s*:", t, re.I):
                        if mode in ("main", "notes", "rubric"): mode = "between"
                        continue
                    if re.match(r"^Assessment Rubric", t, re.I):
                        mode = "rubric"; continue
                    if cur is not None and mode != "appendix":
                        if re.match(r"^Community Service Learning Class Activity", t, re.I) or re.match(r"^APPENDIX\s*1\b", t, re.I):
                            mode = "csl"; continue
                    if cur is not None and re.match(r"^APPENDIX\s*2\b", t, re.I):
                        mode = "appendix"; continue
                    if cur is not None and re.match(r"^APPENDIX\s*3\b", t, re.I):
                        mode = "end"; continue
                    if mode in ("main", "notes") and cur is not None:
                        cur["notes_lines"].append(t); mode = "notes"
                    continue
                # ---- table row ----
                row = val
                first = row[0].strip()
                joined = " ".join(row)
                if re.search(r"Suggested\s+Non-Formal|Non-Formal\s+Activities", joined, re.I) and "Assessment" in joined:
                    mode = "appendix"; continue
                if mode == "appendix":
                    P.appendix.append({"cells": [tidy(c) for c in row], "page": pi}); continue
                if "Suggested PCIs" in joined and "Specific Learning" in joined:
                    mode = "csl"; continue
                if mode == "csl":
                    continue
                if re.match(r"^\s*Assessment Rubric", first, re.I):
                    mode = "rubric"; continue
                if len(row) >= 2 and row[1].strip().lower().startswith("exceeds"):
                    mode = "rubric"; continue
                if len(row) >= 5 and "Specific Learning Outcomes" in row[2]:
                    continue  # header row of a sub-strand table
                if mode == "rubric":
                    if first.lower().startswith("ability") or (len(row) >= 5 and first and not NOTE_HEAD.match(first) and row[1].strip()):
                        P.rubrics.append({"cells": [tidy(c) for c in row[:5]], "page": pi,
                                          "after": last_sub_for_rubric["code"] if last_sub_for_rubric else None})
                        continue
                    if CODE.match(row[1] if len(row) > 1 else ""):
                        pass   # falls through to new sub-strand
                    elif not joined.strip():
                        continue
                    elif mode == "rubric" and len(row) >= 5 and not first and not row[2].strip() and row[1].strip():
                        continue
                # new sub-strand data row
                if len(row) >= 5 and CODE.match(row[1].strip()):
                    code = CODE.match(row[1].strip()).group(1)
                    sname_raw = tidy(row[1])
                    mm = LESSONS.search(sname_raw)
                    lessons = int(mm.group(1)) if mm else None
                    name = tidy(LESSONS.sub("", sname_raw))
                    name = re.sub(r"^\d+\.\d+\s*", "", name).strip()
                    sm = re.match(r"^\s*(\d+\.\d+)\s*(.*)$", tidy(row[0]))
                    if sm and sm.group(2):
                        P.strands[sm.group(1)] = sm.group(2).strip()
                        cur_strand = sm.group(1)
                    cur = {"code": code, "name": name, "raw_name": sname_raw, "lessons": lessons,
                           "strand_no": cur_strand, "page_start": pi, "page_end": pi, "printed_start": printed,
                           "slo_cells": [row[2]], "exp_cells": [row[3]], "kiq_cells": [row[4]], "notes_lines": []}
                    P.subs.append(cur); last_sub_for_rubric = cur; mode = "main"
                    continue
                if cur is None: continue
                # continuation of main table (cols 0,1 blank, content in 2..4)
                if len(row) >= 5 and not row[0].strip() and not row[1].strip() and any(c.strip() for c in row[2:5]) and mode in ("main", "notes"):
                    cur["slo_cells"].append(row[2]); cur["exp_cells"].append(row[3]); cur["kiq_cells"].append(row[4])
                    cur["page_end"] = pi; continue
                if mode in ("main", "notes", "between") and (NOTE_HEAD.match(first) or (cur["notes_lines"] and not first.startswith("Strand"))):
                    if mode == "between":
                        continue
                    cur["notes_lines"].extend([l for l in joined_lines(row)])
                    cur["page_end"] = max(cur["page_end"], pi); mode = "notes"; continue
        # finalize
        for s in P.subs:
            finalize_sub(s, P, fix_deg)
    attach_rubrics(P)
    attach_appendix(P)
    return P


def joined_lines(row):
    out = []
    for c in row:
        for l in (c or "").split("\n"):
            if l.strip() and not FOOTER.search(l): out.append(l.strip())
    return out


def split_items(text_cells):
    """Split bulleted text into items; wrapped lines are joined, sub-bullets (✔) are folded into the parent."""
    lines = []
    for c in text_cells:
        c = re.sub(r"(?is)^\s*The\s+learner\s+is\s+guided\s+to\s*:?", "", c or "")
        ls = [l.rstrip() for l in c.split("\n")]
        bi = next((i for i, l in enumerate(ls) if l.strip()[:1] in BULLETS + "-–"), None)
        if bi:                                                                # text before the first bullet that ends with ':' is a lead-in ("Mwanafunzi aelekezwe:", "Learners are guided to:")
            pre = " ".join(l.strip() for l in ls[:bi] if l.strip())
            if pre.endswith(":") and len(pre.split()) <= 12: ls = ls[bi:]
        lines.extend(ls)
    items, cur = [], None
    for l in lines:
        s = l.strip()
        if not s: continue
        if re.match(r"^The learner is guided to\s*:?\s*$", s, re.I): continue
        if s[0] in "●•▪◦■-" and (len(s) == 1 or s[1] in " \t" or s[0] in "●•▪◦■"):
            cur = [s.lstrip(BULLETS + "-– ").strip()]; items.append(cur)
        elif s[0] in "✔✓":
            sub = s.lstrip("✔✓ ").strip()
            if cur is None: cur = [sub]; items.append(cur)
            else: cur.append("§" + sub)
        else:
            if cur is None: cur = [s]; items.append(cur)
            else: cur.append(s)
    out = []
    for it in items:
        main, subs, buf = [], [], None
        for p in it:
            if p.startswith("§"):
                subs.append(p[1:]); buf = subs
            elif buf is subs and subs:
                subs[-1] += " " + p
            else:
                main.append(p)
        t = tidy(" ".join(main))
        if subs: t = t.rstrip(":") + ": " + "; ".join(tidy(x) for x in subs)
        out.append(t)
    return out


def finalize_sub(s, P, fix_deg):
    pg = s["page_start"]
    # SLOs
    raw = "\n".join(c or "" for c in s["slo_cells"])
    raw = re.sub(r"(?is)^\s*By\s+the\s+end\s+of\s+the\s+sub[\s-]*strands?[,\s]*the\s+learner\s+should\s+be\s+able\s+to\s*:?", "", raw.strip())
    parts = re.split(r"(?m)^\s*\(?([a-z])\)\s+", raw)
    slos = []
    if len(parts) >= 3:
        for i in range(1, len(parts) - 1, 2):
            slos.append((parts[i], tidy(parts[i + 1])))
    elif tidy(raw):
        slos.append(("a", tidy(raw)))
        P.flags.append(("warning", "slo_unlettered", "Outcomes not lettered; kept as one outcome", pg, s["code"]))
    s["slos"] = []
    for L, t in slos:
        txt, ch = norm_math(t, fix_deg)
        s["slos"].append({"letter": L, "raw": t, "text": txt, "kind": "attitudinal" if ATTITUDE.match(t) else "cognitive"})
        if ch: P.flags.append(("info", "symbol_repaired", f"Superscript/degree repaired in outcome {L}", pg, s["code"]))
    letters = [x["letter"] for x in s["slos"]]
    if len(set(letters)) != len(letters):                                    # lettering restarted (outcomes continued in a second block): number them in order
        for i, x in enumerate(s["slos"]): x["letter"] = chr(97 + i) if i < 26 else f"z{i}"
        P.flags.append(("warning", "slo_letters_renumbered", "Outcome letters repeated; renumbered in reading order", pg, s["code"]))
        letters = [x["letter"] for x in s["slos"]]
    if letters and letters != [chr(97 + i) for i in range(len(letters))]:
        P.flags.append(("warning", "slo_letter_gap", f"Outcome letters not consecutive: {letters}", pg, s["code"]))
    # experiences
    exps = split_items(s["exp_cells"])
    s["exps"] = []
    for t in exps:
        txt, ch = norm_math(t, fix_deg)
        s["exps"].append({"raw": t, "text": txt})
        if ch: P.flags.append(("info", "symbol_repaired", "Superscript/degree repaired in experience", pg, s["code"]))
    # KIQ
    kraw = "\n".join(c or "" for c in s["kiq_cells"])
    kp = re.split(r"(?m)^\s*\d+\.\s+", kraw)
    ks = [tidy(x) for x in kp if tidy(x)]
    s["kiqs"] = ks
    # notes
    s["notes"] = parse_notes(s["notes_lines"])
    # flags
    if not s["lessons"]: P.flags.append(("error", "lessons_missing", "Suggested number of lessons not found", pg, s["code"]))
    if not s["slos"]: P.flags.append(("error", "slo_missing", "No specific learning outcomes extracted", pg, s["code"]))
    if not s["exps"]: P.flags.append(("error", "exp_missing", "No suggested learning experiences extracted", pg, s["code"]))
    if not s["kiqs"]: P.flags.append(("warning", "kiq_missing", "No inquiry question extracted", pg, s["code"]))
    for k in ("competencies", "values", "pcis", "links"):
        if not s["notes"].get(k): P.flags.append(("info", f"{k}_missing", f"No {k} found for sub-strand", pg, s["code"]))
    blob = " ".join([x["text"] for x in s["slos"]] + [x["text"] for x in s["exps"]])
    if re.search(r"\b\d{2,3}0\b", blob) and re.search(r"construct|angle", blob, re.I) and not fix_deg:
        P.flags.append(("warning", "possible_degree_symbol", "Numbers ending in 0 near 'angle' may have lost a degree sign", pg, s["code"]))


NOTE_SPLIT = [
    ("competencies", re.compile(r"^\s*Core\s+Competenc\w*[^:]*:?\s*", re.I)),
    ("values", re.compile(r"^\s*Values?\s*:?\s*(?=$|[●•\-])|^\s*Values?\s*:\s*", re.I)),
    ("pcis", re.compile(r"^\s*(Pertinent\s+and\s+contemporary\s+Issues\s*(\(PCIs\))?|PCIs?)\s*:?\s*", re.I)),
    ("links", re.compile(r"^\s*Links?\s+to\s+other\s+(subjects|learning\s+areas)\s*:?\s*", re.I)),
]


def parse_notes(lines):
    out = {"competencies": [], "values": [], "pcis": [], "links": []}
    key = None
    cur = None
    for l in lines:
        hit = None
        for k, rx in NOTE_SPLIT:
            m = rx.match(l)
            if m:
                hit = (k, l[m.end():].strip()); break
        if hit:
            key, rest = hit; cur = None
            l = rest
            if not l: continue
        if key is None: continue
        if l[0] in BULLETS + "-" and (len(l) == 1 or l[1] in " \t" or l[0] in BULLETS):
            cur = [l.lstrip(BULLETS + "- ").strip()]; out[key].append(cur)
        elif cur is None or (out[key] and cur and cur[-1].rstrip().endswith(".") and key in ("pcis", "values") and l[:1].isupper() and " as learners" in l):
            cur = [l]; out[key].append(cur)
        else:
            cur.append(l)
    res = {}
    for k, v in out.items():
        if k == "links":
            res[k] = [tidy(" ".join(x)) for x in v] if v else []
            if not res[k]: pass
        else:
            res[k] = [tidy(" ".join(x)) for x in v]
    return res


def attach_rubrics(P):
    for r in P.rubrics:
        c = r["cells"] + [""] * 5
        r["indicator"], r["exceeds"], r["meets"], r["approaches"], r["below"] = c[:5]


def attach_appendix(P):
    names = [s["name"] for s in P.subs]
    cur_strand, last = None, None
    for r in P.appendix:
        c = (r["cells"] + [""] * 5)[:5]
        if c[0].lower() in ("strand",) or c[1].lower().startswith("sub"): continue
        if c[0]: cur_strand = c[0]
        if c[1]:
            last = {"sub": c[1], "methods": c[2], "resources": c[3], "nonformal": c[4], "strand": cur_strand}
            r["_merged"] = last
            r["_new"] = True
        elif last:
            for i, k in enumerate(("methods", "resources", "nonformal")):
                if c[2 + i]: last[k] = (last[k] + " " + c[2 + i]).strip()
    rows = [r["_merged"] for r in P.appendix if r.get("_new")]
    for s in P.subs:
        best, sc = None, 0.0
        for a in rows:
            ratio = difflib.SequenceMatcher(None, s["name"].lower(), a["sub"].lower()).ratio()
            if s["name"].lower() in a["sub"].lower() or a["sub"].lower() in s["name"].lower(): ratio = max(ratio, 0.9)
            if ratio > sc: best, sc = a, ratio
        if best and sc >= 0.72:
            s["appendix"] = {"methods": best["methods"], "resources": best["resources"], "nonformal": best["nonformal"], "match": round(sc, 2)}
        else:
            s["appendix"] = None
            P.flags.append(("warning", "appendix_unmatched", f"No Appendix-2 resources row matched '{s['name']}'", None, s["code"]))
    matched = {id(s["appendix"]) for s in P.subs if s.get("appendix")}
    for a in rows:
        if not any(s.get("appendix") and s["appendix"]["resources"] == a["resources"] and difflib.SequenceMatcher(None, s["name"].lower(), a["sub"].lower()).ratio() >= 0.72 for s in P.subs):
            P.flags.append(("info", "appendix_orphan", f"Appendix 2 lists '{a['sub']}' which has no matching sub-strand", None, None))
