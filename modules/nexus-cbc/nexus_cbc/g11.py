"""Reader for Senior School designs that arrive as picture-only PDFs (browser 'PDF Export' printouts with a DRAFT watermark).

Why a separate reader: these files have no text layer, a diagonal watermark over every page, tables whose column lines move from page to
page, rows that continue across pages, and (Senior School) no per-sub-strand lesson column. The generic engine reads them badly, so this
reader (1) removes the watermark, (2) finds the table column lines page by page, (3) takes the list of strands and sub-strands from the
design's own 'SUMMARY STRANDS AND SUB STRANDS' page, and (4) fills each sub-strand from the detail tables.
Output is the same `extract.Parsed` object the rest of NEXUS uses, so ingestion, training and generation work unchanged.
Nothing is invented: lesson counts are NOT in these designs, so they are left empty here and filled by `allocate_lessons` (clearly flagged)."""
import os, re, json, glob, hashlib, subprocess, tempfile, difflib
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image
from . import extract as X

DPI = 200
CACHE = os.environ.get("NEXUS_OCR_CACHE", "data/ocr_cache")
BUL = set("e©¢«»°•●*·o¥®")          # what tesseract makes of a round bullet
SHOULD = re.compile(r"(?is)^.*?should\s+be\s+able\s+to\s*:?\s*")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ picture handling
def _lines_v(dark, min_len=110):
    """vertical rules as (x, y0, y1) with x clustered over neighbouring pixel columns"""
    H, W = dark.shape; segs = []
    d = np.diff(np.concatenate([np.zeros((1, W), dtype=int), dark.astype(int), np.zeros((1, W), dtype=int)]), axis=0)
    for x in range(W):
        s = np.where(d[:, x] == 1)[0]; e = np.where(d[:, x] == -1)[0]
        for a, b in zip(s, e):
            if b - a >= min_len: segs.append((x, int(a), int(b)))
    out = []
    for x, a, b in sorted(segs):
        for o in out:
            if abs(o[0] - x) <= 3 and a <= o[2] + 6 and b >= o[1] - 6:
                o[0] = (o[0] + x) / 2; o[1] = min(o[1], a); o[2] = max(o[2], b); break
        else: out.append([x, a, b])
    return out


def _lines_h(dark, min_len=250):
    H, W = dark.shape; out = []
    d = np.diff(np.concatenate([np.zeros((H, 1), dtype=int), dark.astype(int), np.zeros((H, 1), dtype=int)], axis=1), axis=1)
    for y in range(H):
        s = np.where(d[y] == 1)[0]; e = np.where(d[y] == -1)[0]
        for a, b in zip(s, e):
            if b - a >= min_len: out.append((y, int(a), int(b)))
    ys = []
    for y, a, b in sorted(out):
        if ys and y - ys[-1][0] <= 3: continue
        ys.append((y, a, b))
    return ys


def read_page(path, n, workdir):
    """-> dict(words=[(x0,x1,y0,y1,text)], vlines=[(x,y0,y1)], hlines=[(y,x0,x1)], size) for page n; cached on disk."""
    key = os.path.join(CACHE, f"{sha(path)[:24]}_g11v2"); os.makedirs(key, exist_ok=True)
    f = os.path.join(key, f"{n:04d}.json")
    if os.path.exists(f): return json.load(open(f))
    subprocess.run(["pdftoppm", "-r", str(DPI), "-gray", "-f", str(n), "-l", str(n), "-png", path, os.path.join(workdir, f"p{n}")], check=True, capture_output=True)
    img = [x for x in glob.glob(os.path.join(workdir, f"p{n}-*.png"))][0]
    a = np.array(Image.open(img).convert("L")); os.remove(img)
    a = np.where(a < 160, a, 255).astype("uint8")                      # the DRAFT watermark is light grey: drop it, keep text and rules
    dark = a < 150; H, W = a.shape
    clean = os.path.join(workdir, f"c{n}.png"); Image.fromarray(np.pad(a, 20, constant_values=255)).save(clean)
    r = subprocess.run(["tesseract", clean, "-", "--psm", "6", "tsv"], capture_output=True, text=True); os.remove(clean)
    words = []
    for line in r.stdout.splitlines()[1:]:
        c = line.split("\t")
        if len(c) < 12 or c[0] != "5" or not c[11].strip(): continue
        try:
            if float(c[10]) < 20: continue
            x, y, w, h = int(c[6]) - 20, int(c[7]) - 20, int(c[8]), int(c[9])
        except ValueError: continue
        words.append((x, x + w, y, y + h, c[11]))
    res = {"words": words, "vlines": _lines_v(dark), "hlines": _lines_h(dark), "size": [W, H]}
    json.dump(res, open(f, "w")); return res


def read_pdf(path, pages=None, workers=4):
    import pdfplumber
    with pdfplumber.open(path) as p: n = len(p.pages)
    todo = list(range(1, n + 1)) if pages is None else pages
    with tempfile.TemporaryDirectory() as td, ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(lambda i: read_page(path, i, td), todo))
    return n, dict(zip(todo, res))


# ------------------------------------------------------------------ layout helpers
def is_picture_design(path):
    """True for the picture-only Senior School printouts this reader is meant for (almost no text layer, print header only)."""
    import pdfplumber
    try:
        with pdfplumber.open(path) as p:
            n = len(p.pages)
            if n < 6: return False
            chars = sum(len(pg.chars) for pg in p.pages[:min(n, 12)]); head = (p.pages[2].extract_text() or "")[:120]
            return chars / min(n, 12) < 120 and ("PDF Export" in head or "about:blank" in head or chars / min(n, 12) < 80)
    except Exception: return False


def _rows(words, tol=11):
    """group word boxes into text lines (top to bottom, left to right)"""
    ws = sorted(words, key=lambda w: ((w[2] + w[3]) / 2, w[0])); lines = []
    for w in ws:
        yc = (w[2] + w[3]) / 2
        if lines and abs(lines[-1]["y"] - yc) <= tol: lines[-1]["w"].append(w); lines[-1]["y"] = (lines[-1]["y"] + yc) / 2
        else: lines.append({"y": yc, "w": [w]})
    for l in lines: l["w"].sort(key=lambda w: w[0])
    return lines


def _txt(ws): return " ".join(w[4] for ws_ in [sorted(ws, key=lambda w: w[0])] for w in ws_)


def _covering(pg, y):
    """x of the vertical rules that cross height y (the table the word sits in)"""
    xs = sorted(v[0] for v in pg["vlines"] if v[1] - 8 <= y <= v[2] + 8)
    out = []
    for x in xs:
        if not out or x - out[-1] > 5: out.append(x)
    return out


def _col(xs, x):
    return sum(1 for b in xs[1:-1] if x >= b - 4)        # 0..len-2 : index of the cell between rules


STRAND_RX2 = re.compile(r"(?i)^(?:STRAND|THEME)\s*[:.]\s*(.*)$")
CODE_RX = re.compile(r"^(\d{1,2})\.(\d{1,2})(?:\.(\d{1,2}))?$")
STRAND_RX = re.compile(r"(?i)^(?:STRAND|THEME|UNIT)\s+(\d+)\s*\.\s*0\s*[:.]?\s*(.*)$")


def _fix_code(t):
    t = re.sub(r"^[^\d]+(?=\d)", "", t.strip()).rstrip(".,;:")
    t = t.replace("l.", "1.").replace("O.", "0.").replace(",", ".")
    return t


# ------------------------------------------------------------------ summary page
def summary(pgs):
    """strands {no: name} and sub-strands [(code, name)] from the design's own summary table."""
    strands, subs = {}, []; found = False; last = None
    for n in sorted(pgs):
        pg = pgs[n]; text = " ".join(w[4] for w in _words(pg)).upper()
        if not found and re.search(r"SUMMARY\s+(OF\s+)?(STRANDS|THEMES)", text) and "TABLE OF CONTENT" not in text: found = True
        if not found: continue
        stop = False
        for l in _rows(_words(pg)):
            t = _txt(l["w"]); xs = _covering(pg, l["y"])
            if STRAND_RX.match(t) or STRAND_RX2.match(t): stop = True; break
            if re.search(r"about:blank|PDF Export", t) or l["y"] < 90 or len(xs) < 3: continue
            cut = xs[-2]; left = [w for w in l["w"] if w[0] < cut - 4]; right = [w for w in l["w"] if w[0] >= cut - 4]
            lt, rt = _txt(left), _txt(right)
            if re.match(r"(?i)^strand$", lt) and re.match(r"(?i)^sub", rt): continue
            m = re.match(r"^(\d{1,2})\s*[\.,]\s*0\.?\s+(.*)", lt)
            if m: strands[m.group(1) + ".0"] = m.group(2).strip(); last = "strand"
            elif lt and strands and last == "strand" and not re.match(r"^\d", lt): strands[list(strands)[-1]] += " " + lt
            m = re.match(r"^(\d{1,2})\s*[\.,]\s*(\d{1,2})(?:\s*\.\s*(\d{1,2}))?\.?\s+(.*)", rt)
            if m and m.group(2) != "0": subs.append([".".join(x for x in (m.group(1), m.group(2), m.group(3)) if x), re.split(r"\s*:\s", m.group(4).strip(), 1)[0]]); last = "sub"
            elif rt and subs and not re.match(r"^\d", rt): subs[-1][1] += " " + rt
            if m or lt: pass
        if stop: break
    subs = [(c, re.sub(r"\s+", " ", nm).strip(" .|")) for c, nm in subs]
    return {k: re.sub(r"\s+", " ", v).strip() for k, v in strands.items()}, subs


# ------------------------------------------------------------------ detail tables
SECTION = re.compile(r"(?i)^(core\s+competenc|values\b|pertinent\s+and|links?\s+to\s+other)")
RUBRIC = re.compile(r"(?i)suggested\s+assessment\s+rubric|assessment\s+rubric")


def _bullet_lines(lines_ws, x_text, col_x0):
    """text lines of one cell; a leading round-bullet glyph becomes ●"""
    out = []
    for l in lines_ws:
        ws = l["w"]; first = ws[0]
        if first[4] in BUL and len(first[4]) == 1 and len(ws) > 1 and ws[1][0] - first[1] < 40 and first[0] - col_x0 < 60:
            out.append("● " + _txt(ws[1:]))
        elif re.match(r"^[●•▪◦■\uf0b7]$", first[4]): out.append("● " + _txt(ws[1:]))
        else: out.append(_txt(ws))
    return out


NOISE = re.compile(r"^[|\]\[}{\\/_~=—–-]{1,3}$")
HEADER_WORDS = {"assessment", "methods", "resources", "non-formal", "nonformal", "activities", "formal", "non", "exceeds", "meets", "approaches", "below", "expectations", "expectation", "outcomes", "experiences", "inquiry", "question(s)", "questions", "suggested", "key", "learning", "specific", "strand", "sub", "level", "indicator", "question", "(s)"}


def _is_code(c, sub_codes):
    """a sub-strand code; when the summary gave a list only those count, otherwise any N.M with a plausible number"""
    m = CODE_RX.match(c)
    if not m: return False
    if sub_codes: return c in sub_codes
    return 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 25 and (m.group(3) is None or 1 <= int(m.group(3)) <= 15)


GLUED = re.compile(r"^(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)\.?(?=[A-Za-z])(.+)$")


def _words(pg):
    out = []
    for w in pg["words"]:
        if NOISE.match(w[4]): continue
        m = GLUED.match(w[4])                                   # '1.1The' -> '1.1' 'The'
        if m:
            k = len(m.group(1)) / max(1, len(w[4])); cut = w[0] + (w[1] - w[0]) * k
            out.append((w[0], cut, w[2], w[3], m.group(1))); out.append((cut + 1, w[1], w[2], w[3], m.group(2)))
        else: out.append(w)
    return out


def _events(pg):
    """items of one page in reading order: ('tab', col, line) for text inside a 6-rule table, ('free', None, line) elsewhere"""
    tab, free = {}, []
    for w in _words(pg):
        y = (w[2] + w[3]) / 2; xs = _covering(pg, y)
        if len(xs) >= 6: tab.setdefault(min(_col(xs, w[0]), 4), []).append((w, xs))
        else: free.append(w)
    ev = []
    for l in _rows(free): ev.append({"y": l["y"], "kind": "free", "col": None, "w": l["w"], "xs": _covering(pg, l["y"])})
    for c, items in tab.items():
        ws = sorted(items, key=lambda it: ((it[0][2] + it[0][3]) / 2, it[0][0])); lines = []
        for w, xs in ws:
            yc = (w[2] + w[3]) / 2
            if lines and abs(lines[-1]["y"] - yc) <= 11: lines[-1]["w"].append(w); lines[-1]["y"] = (lines[-1]["y"] + yc) / 2
            else: lines.append({"y": yc, "w": [w], "xs": xs})
        for l in lines:
            l["w"].sort(key=lambda w: w[0]); ev.append({"y": l["y"], "kind": "tab", "col": c, "w": l["w"], "xs": l["xs"]})
    return ev


def details(pgs, sub_codes, expect=None):
    """Walk the pages in reading order; returns {code: {...cells...}}, rubric lines."""
    data = {}; cur = None; mode = None; rub = []; hdr_skip = 0; headings = {}; apx = []
    exp_codes = [c for c, _ in (expect or [])]; ptr = [0]
    for n in sorted(pgs):
        pg = pgs[n]; ev = _events(pg)
        ev.sort(key=lambda e: e["y"]); last_row_y = -999
        for e in ev:                                                           # a sub-strand code opens its row: everything level with it belongs to it
            e["k"] = e["y"]
            if e["kind"] == "tab" and e["col"] == 1:
                cw = re.sub(r"^[\{\[\(|]+", "", _fix_code(e["w"][0][4]))
                if _is_code(cw, sub_codes):
                    e["k"] = e["y"] - 16; e["code"] = cw; last_row_y = e["y"]
                    if expect and cw in exp_codes: ptr[0] = exp_codes.index(cw) + 1
                elif expect and ptr[0] < len(expect) and n > 5:
                    code, nm = expect[ptr[0]]; fw = re.sub(r"[^a-z]", "", e["w"][0][4].lower()); nw = re.sub(r"[^a-z]", "", (nm.split() or [""])[0].lower())
                    if fw and nw and len(nw) > 3 and difflib.SequenceMatcher(None, fw, nw).ratio() >= 0.85 and e["y"] > 200 and e["y"] - last_row_y > 130 and not (cur and cur == code):
                        e["k"] = e["y"] - 16; e["code"] = code; ptr[0] += 1; last_row_y = e["y"]
        ev.sort(key=lambda e: (e["k"], e["col"] if e["col"] is not None else -1))
        for e in ev:
            ws = e["w"]; y = e["y"]; t = _txt(ws); xs = e["xs"]
            if re.search(r"about:blank|PDF Export", t) or re.match(r"^\d{1,3}/\d{1,3}$", t) or re.match(r"^\d{1,3}$", t) or re.match(r"^\W*[ivxl]{1,5}\W*$", t): continue
            if y < 90 or y > pg["size"][1] - 120: continue
            if e["kind"] == "free" and re.match(r"(?i)^appendix\b", t) and cur is not None: mode = "appendix"; continue
            if RUBRIC.search(t) and e["kind"] == "free": mode = "rubric"; continue
            if e["kind"] == "free":
                m = STRAND_RX.match(t)
                if m:
                    mode = "table"; hdr_skip = 0; headings.setdefault(m.group(1) + ".0", m.group(2).strip(" :."))
                    continue
                m = STRAND_RX2.match(t)
                if m and re.search(r"[A-Za-z]{3}", m.group(1)):
                    mode = "table"; hdr_skip = 0; headings.setdefault(f"{len(headings) + 1}.0", m.group(1).strip(" :."))
                    continue
                if cur and (mode in ("notes", "table") or SECTION.match(t)):
                    if SECTION.match(t) or mode == "notes":
                        mode = "notes"; off = ws[0][0] - (xs[0] if xs else 227); first = ws[0]
                        body = _txt(ws[1:]) if (first[4] in BUL and len(first[4]) == 1 and len(ws) > 1) else t
                        if SECTION.match(t): data[cur]["notes"].append(t)
                        elif off < 36 or (first[4] in BUL and len(first[4]) == 1): data[cur]["notes"].append("● " + body)
                        else: data[cur]["notes"].append(t)
                continue
            col = e["col"]
            if mode == "appendix":
                lw = [re.sub(r"[^a-z()]", "", w[4].lower()) for w in ws]
                if not (any(x in HEADER_WORDS for x in lw) and all(x in HEADER_WORDS or not x for x in lw)): apx.append((n, y, col, ws, xs))
                continue
            low = [re.sub(r"[^a-z()]", "", w[4].lower()) for w in ws]
            if any(x in HEADER_WORDS for x in low) and all(x in HEADER_WORDS or not x for x in low):
                if "sub" in low or "strand" in low: mode = "table" if mode != "rubric" else mode
                continue
            if mode == "rubric":
                if col == 1 and len(ws) and _is_code(_fix_code(ws[0][4]), sub_codes): mode = "table"
                else: rub.append((n, y, col, ws, cur)); continue
            if col == 1 and (e.get("code") or _is_code(_fix_code(ws[0][4]), sub_codes)):
                cur = e.get("code") or _fix_code(ws[0][4]); mode = "table"
                data.setdefault(cur, {"page": n, "name_cell": [], "slo": [], "exp": [], "kiq": [], "notes": [], "page_end": n})
                if _is_code(re.sub(r"^[\{\[\(|]+", "", _fix_code(ws[0][4])), sub_codes): ws = ws[1:]
                if not ws: continue
            if cur is None or col == 0: continue
            mode = "table"; d = data[cur]; d["page_end"] = n
            off = ws[0][0] - xs[min(col, len(xs) - 2)]
            d[{1: "name_cell", 2: "slo", 3: "exp", 4: "kiq"}[col]].append({"l": {"w": ws, "y": y}, "x0": xs[min(col, len(xs) - 2)], "page": n, "off": off})
    details.headings = headings; details.appendix = apx
    return data, rub


try: VERBS = json.load(open(os.path.join(os.path.dirname(__file__), "g11_verbs.json")))
except Exception: VERBS = {"slo": [], "exp": []}
VERB = {k: set(v) for k, v in VERBS.items()}
STOP = {"and", "or", "to", "the", "of", "in", "with", "a", "an", "for", "on", "as", "by", "that", "which", "from", "at", "into", "their", "its", "e.g.", "i.e."}


def _items(items, strip_bullet=True, loose=None):
    """cell -> list of items. A line that starts at the cell's left margin (offset ~12 px) begins a new item; a wrapped line is indented (~48 px).
    loose=True also starts an item where the previous line ended with , ; . and the next begins lowercase with a content word (round bullets and
    'a)' markers are often lost by OCR, leaving every line at the same indent)."""
    out = []
    for it in items:
        ws = it["l"]["w"]; txt = _txt(ws); start = it["off"] < 32
        if start and strip_bullet and ws and len(ws[0][4]) <= 2 and (ws[0][4] in BUL or not re.search(r"[A-Za-z0-9]", ws[0][4])) and len(ws) > 1: txt = _txt(ws[1:])
        if not start and loose and out and re.search(r"[,;.]$", out[-1].strip()) and out[-1].count("(") <= out[-1].count(")"):
            fw = ws[0][4]
            if fw[:1].islower() and fw.lower().strip(",.;:«") in VERB.get(loose, ()): start = True
        if start or not out: out.append(txt)
        else: out[-1] += " " + txt
    out = [re.sub(r"^(?:[|«»©¢®@•●*¥]+[a-z]?\s*|e[@©¢]\s*|e\s+(?=[a-z]{3}))", "", re.sub(r"\s+", " ", t).strip()) for t in out]
    return [t.strip() for t in out if t.strip()]


CONN = {"and", "of", "in", "for", "the", "to", "with", "on", "a", "an", "at", "by", "&", "/"}


def _extend(sn, extra):
    """a summary name cut short by wrapping may be completed from the table cell; stop at the first lowercase content word"""
    out = []
    for w in extra.split():
        if len(out) >= 3 or (w[:1].islower() and w.lower() not in CONN): break
        out.append(w)
    if out and out[0].lower() in {x.lower() for x in sn.split()}: out = []          # the cell repeats a word of the name: the content starts here
    while out and out[-1].lower() in CONN: out.pop()
    return (sn + " " + " ".join(out)).strip()


def _cap(name, n=64):
    name = re.sub(r"\s+", " ", name).strip(" .|:")
    if len(name) <= n: return name
    cut = name[:n].rsplit(" ", 1)[0]
    return cut.strip(" .|:,;")


def _name_of(items):
    """the sub-strand's own name: the first lines of its cell, up to the first bullet or indented content line"""
    lines = []; base = None
    for it in items:
        ws = it["l"]["w"]; t = _txt(ws)
        if base is None: base = it["off"]
        glyph = ws and len(ws[0][4]) <= 2 and (ws[0][4] in BUL or not re.search(r"[A-Za-z0-9]", ws[0][4])) and len(ws) > 1
        if lines and (glyph or it["off"] > base + 10 or it["page"] != items[0]["page"]): break
        lines.append(t)
        if len(lines) >= 4: break
    return re.sub(r"\s+", " ", " ".join(lines)).strip(" .|:")


def _slo_cells(items):
    its = _items(items, strip_bullet=False, loose='slo')
    # drop the lead-in 'By the end of the sub strand, the learner should be able to:' (it may be split over several short items)
    LEAD = re.compile(r"(?i)^(by the end|strand,? the learner|the learner should|learner should|should be able|able to|sub[\s-]*strand)")
    while its and len(its[0]) < 70 and LEAD.match(its[0].strip()) and not re.search(r"(?i)able\s+to\s*[:;.]?\s*\S{6,}", its[0]): its.pop(0)
    if its and re.search(r"(?i)able\s+to", its[0]): its[0] = re.sub(r"(?is)^.*?able\s+to\s*[:;.]?\s*", "", its[0])
    its = [re.sub(r"^\(?[a-z0-9©¢|!@®]{1,3}[\)\]}]\s*", "", t) for t in its if t.strip()]                       # garbled 'a)' markers are replaced by clean lettering
    its = [t for t in its if len(re.findall(r"[A-Za-z]", t)) >= 6]
    return ["\n".join(f"{chr(97 + i)}) {t}" for i, t in enumerate(its))]


def _exp_cells(items):
    its = _items(items, loose='exp')
    its = [t for t in its if not re.match(r"(?i)^the learner is guided to\s*:?\s*$", t)]
    GUIDED = r"(?i)^(?:(?:the|ihe|lhe|he|e)\s+)?le[a-z]{2,4}ners?\s+(?:is|are)\s+guided\s+to\s*:?\s*"
    its = [re.sub(GUIDED, "", re.sub(GUIDED, "", t)).strip() for t in its]
    its = [t for t in its if len(re.findall(r"[A-Za-z]", t)) >= 8]              # drop OCR crumbs (';', 'resources', stray lead-ins)
    return ["\n".join("● " + t for t in its)]


def _kiq_cells(items):
    t = " ".join(_items(items, strip_bullet=False)); t = re.sub(r"(?i)\b(suggested\s+)?key\s+inquiry\s+questions?\s*(\(s\))?", "", t)
    qs = [q.strip() for q in re.split(r"(?<=\?)\s+", t) if q.strip()]
    return ["\n".join(f"{i}. " + re.sub(r"^\d+\s*[\.\)]\s*", "", q) for i, q in enumerate(qs, 1))]


def _fix_letters(raw):
    """tesseract often reads 'b)' as 'b' + space or 'bj', 'c)' as 'c)'; re-letter obvious lettered lines in order"""
    return raw


def build_appendix(apx):
    """rows of the appendix tables: sub-strand name | assessment methods | learning resources | non-formal activities"""
    rows = []; cur = None
    ordered = sorted(apx, key=lambda r: (r[0], r[1], r[2]))
    for n, y, col, ws, xs in ordered:
        off = ws[0][0] - xs[min(col, len(xs) - 2)] if xs else 0
        txt = _txt(ws)
        if col in (0, 1):
            if col == 1 and (cur is None or cur["page"] != n or y - cur["y"] > 60 or re.match(r"^\d{1,2}\.\d{1,2}", txt)):
                cur = {"name": "", "page": n, "y": y, "cells": {2: [], 3: [], 4: []}}; rows.append(cur)
            if col == 1 and cur is not None: cur["name"] = (cur["name"] + " " + txt).strip(); cur["y"] = y
            continue
        if cur is None: continue
        glyph = len(ws[0][4]) <= 2 and (ws[0][4] in BUL or not re.search(r"[A-Za-z0-9]", ws[0][4])) and len(ws) > 1
        if glyph: txt = _txt(ws[1:])
        lst = cur["cells"].setdefault(min(col, 4), [])
        if (glyph or off < 28) or not lst: lst.append(txt)
        else: lst[-1] += " " + txt
    out = []
    for r in rows:
        nm = re.sub(r"^\d{1,2}\.\d{1,2}\.?\s*", "", r["name"]).strip()
        code = re.match(r"^(\d{1,2}\.\d{1,2})", r["name"])
        f = lambda c: "\n".join("● " + re.sub(r"\s+", " ", t).strip() for t in r["cells"].get(c, []) if len(re.findall(r"[A-Za-z]", t)) >= 4)
        out.append({"code": code.group(1) if code else None, "name": nm, "methods": f(2), "resources": f(3), "nonformal": f(4)})
    return out


def _tok(t): return set(w for w in re.findall(r"[a-z]{3,}", (t or "").lower()))


def attach_appendix(P, rows):
    """appendix rows follow the design's sub-strand order: align by code, then by name similarity (OCR garbles bold names), then by position when the counts agree"""
    import difflib
    rows = [r for r in rows if r["methods"] or r["resources"] or r["nonformal"]]
    asg = {}
    if len(rows) == len(P.subs): asg = {i: i for i in range(len(rows))}
    else:
        used = set(); j0 = 0
        for i, s in enumerate(P.subs):
            best, sc = None, 0.0
            for j in range(len(rows)):
                if j in used: continue
                r = rows[j]
                v = 9 if r["code"] == s["code"] else difflib.SequenceMatcher(None, re.sub(r"[^a-z]", "", s["name"].lower()), re.sub(r"[^a-z]", "", r["name"].lower())).ratio()
                if v > sc and v >= 0.62: best, sc = j, v
            if best is not None: used.add(best); asg[i] = best
    for i, j in asg.items():
        r = rows[j]; P.subs[i]["appendix"] = {"methods": r["methods"] or None, "resources": r["resources"] or None, "nonformal": r["nonformal"] or None}
    if len(asg) < len(P.subs):
        P.flags.append(("info", "appendix_partial", f"Assessment methods / learning resources read for {len(asg)} of {len(P.subs)} sub-strands; the rest use the general resources fallback", None, None))


def build_rubrics(rub, sub_codes):
    """rows of the 'Suggested Assessment Rubric' tables: indicator + four levels. One line per cell; a new indicator starts at the left margin."""
    rows = []; cur_row = None; page = None
    byp = {}
    for n, y, col, ws, after in rub: byp.setdefault(n, []).append((y, col, ws, after))
    for n in sorted(byp):
        for y, col, ws, after in sorted(byp[n], key=lambda r: (r[0], r[1])): pass
        items = sorted(byp[n], key=lambda r: (r[1], r[0]))
        # rows = consecutive indicator blocks; level cells are attached to the indicator whose block they fall inside
        ind = sorted([it for it in items if it[1] == 0], key=lambda r: r[0])
        if not ind: continue
        starts = []; last = None
        for y, col, ws, after in ind:
            if last is None or y - last > 40 or re.match(r"(?i)^(ability|competence|skill|demonstrat)", _txt(ws)) and y - last > 20: starts.append([y, after])
            last = y
        if not starts: continue
        bounds = [st[0] - 30 for st in starts] + [10 ** 6]
        page_rows = [{"cells": [""] * 5, "page": n, "after": st[1]} for st in starts]
        for y, col, ws, after in sorted(items, key=lambda r: (r[1], r[0])):
            k = max(0, sum(1 for b in bounds[:-1] if y >= b) - 1)
            page_rows[k]["cells"][min(col, 4)] = (page_rows[k]["cells"][min(col, 4)] + " " + _txt(ws)).strip()
        rows += [r for r in page_rows if r["cells"][0] and not re.match(r"(?i)^(level|indicator)", r["cells"][0])]
    return rows


# ------------------------------------------------------------------ public
LESSON_WEEKS = 36            # teaching weeks used to turn a weekly allocation into a yearly one (13 + 14 + 9 in the 2026 calendar)
WEEKLY = {"community service learning": 3, "physical education": 3, "information and communication technology": 2}


def parse(path, file_name=None):
    """-> extract.Parsed for a picture-only Senior School design."""
    from . import identify
    from .learn import engine
    file_name = file_name or os.path.basename(path)
    n, pgs = read_pdf(path)
    P = X.Parsed()
    ctext = identify.cover_text(path, force_ocr=True)
    idn = identify.identify(ctext, file_name)
    P.meta = {"grade": idn["grade"], "learning_area": idn["learning_area"], "version": str(idn["edition"]) if idn["edition"] else None, "pages": n,
              "area_identified": bool(idn["learning_area"]), "grade_identified": idn["source"]["grade"] == "cover", "edition": idn["edition"],
              "combined_grades": idn["combined_grades"], "cover_notes": idn["notes"], "parser": "senior-picture", "confidence": 0.9, "ocr_pages": n}
    strands, subs = summary(pgs)
    data, rub = details(pgs, None, sorted(subs, key=lambda x: tuple(int(v) for v in x[0].split("."))))                                     # discover every sub-strand table, whatever the summary page gave
    heads = getattr(details, "headings", {})
    known = {c for c, _ in subs}
    for code, d in data.items():
        if code not in known and (d["slo"] or d["exp"]):
            first = _items(d["name_cell"])
            subs.append((code, re.sub(r"\s+", " ", (first[0] if first else "")).strip(" .|")))
            P.flags.append(("info", "substrand_from_table", f"Sub-strand {code} was not read from the summary page; taken from its own table", d["page"], code))
    best = {}
    for code, nm in subs: best.setdefault(code, nm)
    for code, d in data.items():
        if not (d["slo"] or d["exp"]): continue
        dn = _name_of(d["name_cell"]); sn = best.get(code)
        if sn is None:
            best[code] = dn; P.flags.append(("info", "substrand_from_table", f"Sub-strand {code} was not read from the summary page; taken from its own table", d["page"], code))
        elif dn and dn.lower().startswith(sn.lower()) and len(dn) > len(sn): best[code] = dn if len(dn.split()) <= 4 else _extend(sn, dn[len(sn):])
        elif not sn: best[code] = dn
    subs = sorted(best.items(), key=lambda x: tuple(int(v) for v in x[0].split(".")))
    sm = {"and", "of", "in", "for", "the", "to", "with", "on", "a", "an", "at", "by"}
    def smart(t):
        t = re.sub(r"\s+", " ", t).strip(" :.")
        up = [w for w in t.split() if w.isupper() or not w.isalpha()]
        toks = [w for w in t.split() if (w.isupper() or not w.isalpha() or len(up) < len(t.split()) / 2)] if len(up) >= len(t.split()) / 2 else t.split()
        toks = [w for w in toks if re.search(r"[A-Za-z]{2,}|^[&/-]$|^\(.*\)$", w) or w in ("&",)]
        return " ".join(w.lower() if (i and w.lower() in sm) else (w.capitalize() if w.isupper() and len(w) > 1 else w) for i, w in enumerate(toks))
    for k, v in heads.items():
        h = smart(v)
        if h: strands[k] = h
    for c, _ in subs:
        k = c.split(".")[0] + ".0"
        if k not in strands: strands[k] = f"Strand {k}"
    P.strands = dict(sorted(strands.items(), key=lambda kv: int(kv[0].split(".")[0])))
    seq = {}
    for c, _ in subs:
        if c.count(".") == 1: seq.setdefault(c.split(".")[0], []).append(int(c.split(".")[1]))
    for k, v in seq.items():
        if v != list(range(1, len(v) + 1)): P.flags.append(("warning", "code_gap", f"Strand {k}.0 sub-strand numbers are {v}: a sub-strand may be missing or misnumbered by OCR - compare with the printed design", None, None))
    codes = {c for c, _ in subs}
    for code, name in subs:
        d = data.get(code)
        if d is None:
            P.flags.append(("error", "substrand_not_found", f"Sub-strand {code} {name} is in the summary but its table was not found", None, code)); continue
        strand_no = code.split(".")[0] + ".0"
        content = _items(d["name_cell"])
        # the sub-strand cell holds the name (again) and then the suggested content: keep only the content
        nm_words = set(re.findall(r"[a-z]+", name.lower()))
        while content and (set(re.findall(r"[a-z]+", content[0].lower())) <= nm_words or not content[0].strip()): content.pop(0)
        name = _cap(name)
        s = {"code": code, "name": name, "raw_name": (f"{code} {name}" + (" | " + " ".join(content) if content else "")), "lessons": None, "strand_no": strand_no,
             "page_start": d["page"], "page_end": d["page_end"], "printed_start": None,
             "slo_cells": _slo_cells(d["slo"]), "exp_cells": _exp_cells(d["exp"]), "kiq_cells": _kiq_cells(d["kiq"]),
             "notes_lines": [x for x in d["notes"]], "content": content}
        P.subs.append(s)
    lowm = bool(P.meta.get("learning_area") and re.search(r"math", P.meta["learning_area"], re.I))
    for s in P.subs:
        X.finalize_sub(s, P, lowm)
        if len(s["slos"]) == 1 and len(s["slos"][0]["text"]) > 320: pass
    try: attach_appendix(P, build_appendix(getattr(details, "appendix", [])))
    except Exception as e: P.flags.append(("info", "appendix_unreadable", f"Appendix of assessment methods and learning resources could not be read: {str(e)[:80]}", None, None))
    P.rubrics = [dict(r, cells=r["cells"]) for r in build_rubrics(rub, codes)]
    X.attach_rubrics(P)
    P.flags = [f for f in P.flags if f[1] != "lessons_missing"]           # replaced by the labelled school allocation
    P.flags.append(("warning", "ocr_used", f"{n} picture pages were read with OCR (watermark removed) - verify wording against the printed design", None, None))
    P.flags.append(("info", "no_lesson_column", "This design states no suggested lessons per sub-strand; the school allocation (equal share of the subject's yearly lessons) is applied by NEXUS and labelled as such", None, None))
    return P


def weekly_lessons(area):
    return WEEKLY.get((area or "").lower(), 5)


def allocate_lessons(con, doc_id):
    """Designs without per-sub-strand lessons: equal share of (weekly lessons x teaching weeks), remainder to the first sub-strands.
    Written into sub_strand.suggested_lessons, recorded in curriculum_document.cover_notes and a review flag so it is never mistaken for a KICD figure."""
    d = con.execute("SELECT grade,learning_area,cover_notes FROM curriculum_document WHERE id=?", (doc_id,)).fetchone()
    subs = con.execute("SELECT id,code FROM sub_strand WHERE doc_id=? ORDER BY id", (doc_id,)).fetchall()
    if not subs: return 0
    wk = weekly_lessons(d["learning_area"]); total = wk * LESSON_WEEKS; base, extra = divmod(total, len(subs))
    for i, s in enumerate(subs):
        con.execute("UPDATE sub_strand SET suggested_lessons=? WHERE id=?", (base + (1 if i < extra else 0), s["id"]))
    con.execute("DELETE FROM review_flag WHERE doc_id=? AND code='lessons_missing'", (doc_id,))
    note = (f"Lessons per sub-strand are not stated in the KICD design. NEXUS allocated {wk} lessons a week x {LESSON_WEEKS} weeks = {total} lessons equally across {len(subs)} sub-strands "
            f"(school allocation, editable by the teacher).")
    cn = json.loads(d["cover_notes"]) if d["cover_notes"] and str(d["cover_notes"]).startswith("[") else ([d["cover_notes"]] if d["cover_notes"] else [])
    cn = [x for x in cn if "school allocation" not in str(x)] + [note]
    con.execute("UPDATE curriculum_document SET cover_notes=? WHERE id=?", (json.dumps(cn), doc_id))
    con.execute("INSERT INTO review_flag(doc_id,sub_strand_id,severity,code,message,pdf_page) VALUES(?,?,?,?,?,?)", (doc_id, None, "info", "lessons_school_allocation", note, None))
    con.commit(); return total


def allocate_if_missing(con, doc_id):
    """Senior School design (Grade 10-12) with no lesson counts at all in any sub-strand -> school allocation (see allocate_lessons)."""
    d = con.execute("SELECT grade FROM curriculum_document WHERE id=?", (doc_id,)).fetchone()
    if not d or str(d["grade"]) not in ("10", "11", "12"): return 0
    r = con.execute("SELECT COUNT(*) n, SUM(suggested_lessons IS NULL OR suggested_lessons=0) z FROM sub_strand WHERE doc_id=?", (doc_id,)).fetchone()
    return allocate_lessons(con, doc_id) if r["n"] and r["z"] == r["n"] else 0
