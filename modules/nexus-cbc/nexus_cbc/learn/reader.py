"""Universal page reader: text-layer PDFs (ruled tables) and scanned PDFs (OCR + column projection)."""
import hashlib, json, os, re, subprocess, tempfile, shutil
from concurrent.futures import ThreadPoolExecutor
import pdfplumber
from . import seed

PUA = re.compile("[\uf0a7\uf0b7\uf0d8\uf076\uf0fc]")
FOOT = re.compile(r"(Property of the Government|Not for Sale|^\s*Page\s*\|\s*\w+|^\s*\d{1,3}\s*(Not for Sale)?\s*$|^\s*~+\s*$)", re.I)
CODE_START = re.compile(r"^\s*(\d+\.\d+(?:\.\d+)*)\b")
OCR_DIR = os.environ.get("NEXUS_OCR_CACHE", "data/ocr_cache")
DPI = 300; PAD = 80


class Word:
    __slots__ = ("x0", "x1", "top", "bottom", "text")
    def __init__(self, x0, x1, top, bottom, text): self.x0, self.x1, self.top, self.bottom, self.text = x0, x1, top, bottom, text


class PageData:
    def __init__(self, n):
        self.n = n; self.printed = None; self.tables = []; self.words = []; self.ocr = False; self.projected = False; self.width = 595

    def __repr__(self): return f"<Page {self.n} tables={len(self.tables)} words={len(self.words)} ocr={self.ocr}>"


def clean_cell(c): return PUA.sub("●", (c or "")).replace("\u00a0", " ")


# --------------------------------------------------------------------------- OCR
def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()[:16]


def ocr_pages(path, page_numbers, workers=4):
    """OCR the given 1-based pages with tesseract (cached). Returns {page: [Word]} in PDF points."""
    cache = os.path.join(OCR_DIR, f"{_sha(path)}_{DPI}p4"); os.makedirs(cache, exist_ok=True); out = {}
    todo = []
    for n in page_numbers:
        f = os.path.join(cache, f"{n:04d}.json")
        if os.path.exists(f): out[n] = [Word(*w) for w in json.load(open(f))]
        else: todo.append(n)

    def work(n):
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["pdftoppm", "-r", str(DPI), "-gray", "-f", str(n), "-l", str(n), "-png", path, os.path.join(td, "p")], check=True, capture_output=True)
            img = [x for x in os.listdir(td) if x.endswith(".png")][0]
            from PIL import Image, ImageOps
            im = ImageOps.expand(Image.open(os.path.join(td, img)).convert("L"), border=PAD, fill=255); im.save(os.path.join(td, img))      # text touching the page edge is often dropped by tesseract
            r = subprocess.run(["tesseract", os.path.join(td, img), "-", "--psm", "4", "tsv"], capture_output=True, text=True)
        ws = []; k = 72.0 / DPI
        for line in r.stdout.splitlines()[1:]:
            c = line.split("\t")
            if len(c) < 12 or c[0] != "5" or not c[11].strip(): continue
            try:
                if float(c[10]) < 25: continue
                x, y, w, h = (int(c[6]) - PAD, int(c[7]) - PAD, int(c[8]), int(c[9]))
            except ValueError: continue
            ws.append((x * k, (x + w) * k, y * k, (y + h) * k, c[11]))
        json.dump(ws, open(os.path.join(cache, f"{n:04d}.json"), "w")); return n, [Word(*w) for w in ws]

    with ThreadPoolExecutor(workers) as ex:
        for n, ws in ex.map(work, todo): out[n] = ws
    return out


# --------------------------------------------------------------------------- reading
def _image_cover(pg):
    try: a = sum(max(0, im['x1'] - im['x0']) * max(0, im['bottom'] - im['top']) for im in pg.images)
    except Exception: return 0
    return a / max(1.0, float(pg.width) * float(pg.height))


def read_pdf(path, ocr=True, max_pages=None):
    """-> (pdf info dict, [PageData]). Pages without a text layer are OCR'd; their words are projected into tables later."""
    pages = []
    with pdfplumber.open(path) as pdf:
        n_pages = len(pdf.pages) if not max_pages else min(max_pages, len(pdf.pages))
        scanned = []
        for i in range(n_pages):
            pg = pdf.pages[i]; P = PageData(i + 1); P.width = float(pg.width)
            if len(pg.chars) < 40 or (len(pg.chars) < 200 and _image_cover(pg) > 0.4):     # no text layer, or a picture of a page with only a print header/footer
                scanned.append(i + 1); pages.append(P); continue
            for tb in pg.find_tables():
                rows = [[clean_cell(c) for c in r] for r in tb.extract()]
                P.tables.append({"rows": rows, "bbox": tb.bbox})
            P.words = [Word(w["x0"], w["x1"], w["top"], w["bottom"], PUA.sub("●", w["text"])) for w in pg.extract_words(keep_blank_chars=False, use_text_flow=False)]
            P.printed = _printed(pg.extract_text() or "")
            pages.append(P)
        title = (pdf.pages[0].extract_text() or "")[:600] if len(pdf.pages[0].chars) >= 40 else ""
    info = {"pages": n_pages, "scanned_pages": scanned, "title_text": title}
    if scanned and ocr:
        got = ocr_pages(path, scanned)
        for n in scanned:
            P = pages[n - 1]; P.words = got.get(n, []); P.ocr = True
        if not title: info["title_text"] = " ".join(w.text for w in (pages[0].words if pages and pages[0].words else []))[:600]
    return info, pages


def _printed(text):
    m = re.search(r"Page\s*\|\s*([0-9ivxIVX]+)", text)
    return m.group(1) if m else None


# --------------------------------------------------------------------------- borderless / OCR tables
def group_lines(words, tol=None):
    if not words: return []
    ws = sorted(words, key=lambda w: (round(w.top, 0), w.x0))
    h = sorted(w.bottom - w.top for w in ws)[len(ws) // 2] or 8
    tol = tol or h * 0.6; lines = []; cur = [ws[0]]; ref = ws[0].top
    for w in ws[1:]:
        if abs(w.top - ref) <= tol: cur.append(w)
        else: lines.append(sorted(cur, key=lambda x: x.x0)); cur = [w]; ref = w.top
    lines.append(sorted(cur, key=lambda x: x.x0)); return lines


def _norm(t): return re.sub(r"[^a-z\-]", "", t.lower())


def header_anchors(line_words):
    """Find header cells on a line of words using the starter vocabulary. -> [(role, x0)] left to right (>=1)."""
    toks = [_norm(w.text) for w in line_words]; found = {}
    for i, (w, t) in enumerate(zip(line_words, toks)):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""; prev = toks[i - 1] if i else ""
        role = None
        for r, starters in seed.HEADER_STARTERS.items():
            if t in starters: role = r; break
        if t == "learning":
            if nxt.startswith("experienc") and prev != "suggested": role = "experience"
            elif nxt.startswith("outcome") and prev != "specific": role = "slo"
            else: role = None
        if t == "sub" and role is None: role = "substrand"
        if t == "outcomes" and prev in ("learning", "specific"): role = None
        if t == "inquiry" and prev == "key": role = None
        if t == "key" and nxt.startswith("inquir"): role = "kiq"
        if t == "keying": role = "kiq"
        if t == "lessons" and prev not in ("of", "no", "number"): role = None
        if role and role not in found: found[role] = w.x0
    return sorted(found.items(), key=lambda kv: kv[1])


def learned_anchors(line_words, hm, min_p=0.55):
    """Header cells located with the trained HeaderModel instead of fixed words: classify every 1-4 word window,
    prefer longer confident windows, keep left-to-right non-overlapping ones. Works for any language the model was taught."""
    n = len(line_words); cands = []
    for i in range(n):
        for k in range(4, 0, -1):
            if i + k > n: continue
            txt = " ".join(w.text for w in line_words[i:i + k])
            if len(re.sub(r"\W", "", txt)) < 3: continue
            role, p = hm.predict(txt)
            if role in ("strand", "substrand", "slo", "experience", "kiq", "lessons") and p >= min_p: cands.append((p * (1 + 0.15 * k), i, i + k, role))
    cands.sort(reverse=True); used = set(); found = {}
    for sc, i, j, role in cands:
        if role in found or any(x in used for x in range(i, j)): continue
        found[role] = line_words[i].x0; used.update(range(i, j))
    return sorted(found.items(), key=lambda kv: kv[1])


RUBRIC_WORDS = {"exceeds", "exceeding", "meets", "meeting", "approaches", "approaching", "expectation", "expectations", "matarajio", "rubric", "rubrics", "indicators"}


def is_rubric_page(lines):
    seen = set()
    for l in lines[:14]:
        for w in l: seen.add(_norm(w.text))
    return len(seen & RUBRIC_WORDS) >= 3


def ocr_clean(t):
    t = re.sub(r"(?m)^\s*[|!\]\[]+\s*", "", t); t = re.sub(r"\s[|]\s", " ", t)
    t = re.sub(r"(?m)^\s*[e©«°»¢*]\s+(?=\S)", "● ", t)               # tesseract reads round bullets as e / © / «
    return t


HDR_FILL = {"question", "questions", "question(s)", "(s)", "outcomes", "experiences", "strand", "inquiry", "learning", "specific", "suggested", "key", "sub", "s", "(s)question"}


def project_tables(P, header_hint=None):
    """Build table rows from words by projecting them onto columns anchored at the header words.
    header_hint: [(role, x0)] from an earlier page (continuation pages repeat the same column grid). Returns [rows], anchors."""
    lines = [l for l in group_lines(P.words) if not FOOT.search(" ".join(w.text for w in l))]
    if is_rubric_page(lines): return [], None
    from . import models; hm = models.header_model()
    anchors = None; start = 0
    for i, l in enumerate(lines):
        a = header_anchors(l)
        if len(a) < 3 and len(l) <= 40:
            a2 = learned_anchors(l, hm)
            if len(a2) > len(a): a = a2
        if len(a) >= 3: anchors = a; start = i + 1; break
    if anchors is not None:
        def fill(w):
            t = _norm(w.text)
            return t in HDR_FILL or len(t) <= 3 or any(f.startswith(t) or (len(t) >= 5 and t.startswith(f[:5])) for f in HDR_FILL)
        while start < len(lines) and len(lines[start]) <= 5 and all(fill(w) for w in lines[start]): start += 1
    elif header_hint: anchors = header_hint; start = 0
    else: return [], None
    xs = [x for _, x in anchors]; roles = [r for r, _ in anchors]
    edges = [x - 8 for x in xs] + [1e9]

    def band(w):
        c = (w.x0 + w.x1) / 2
        for i in range(len(xs)):
            if edges[i] <= c < edges[i + 1]: return i
        return None

    rows = []; cur = None
    for l in lines[start:]:
        cells = [[] for _ in xs]
        for w in l:
            b = band(w)
            if b is not None: cells[b].append(w.text)
        texts = [" ".join(c) for c in cells]
        line_txt_raw = None
        line_txt = " ".join(t for t in texts if t)
        if not line_txt: continue
        first_role_idx = {r: i for i, r in enumerate(roles)}
        sub_i = first_role_idx.get("substrand"); str_i = first_role_idx.get("strand")
        note = re.match(r"^\s*(core\s+compet|values?\b|pertinent|link\s*s?\s+to|link\s+to|suggested\s+community)", texts[0] or line_txt, re.I) or re.match(r"^\s*(core\s+compet)", line_txt, re.I)
        sub_txt = texts[sub_i] if sub_i is not None else ""
        strand_code = bool(str_i is not None and CODE_START.match(texts[str_i] or ""))
        new_row = bool(sub_txt and CODE_START.match(sub_txt))
        if note and not new_row:
            if cur is not None and cur.get("_note"): cur["cells"][0] += "\n" + line_txt
            else:
                if cur: rows.append(cur["cells"])
                cur = {"cells": [line_txt] + [""] * (len(xs) - 1), "_note": True}
            continue
        if cur is not None and cur.get("_note") and not new_row:
            cur["cells"][0] += "\n" + line_txt; continue                      # note block (competencies, values, PCIs, links) runs until the next sub-strand
        if new_row or cur is None:
            if cur: rows.append(cur["cells"])
            cur = {"cells": texts[:], "_note": False}
        else:
            for i, t in enumerate(texts):
                if t: cur["cells"][i] = (cur["cells"][i] + "\n" + t) if cur["cells"][i] else t
    if cur: rows.append(cur["cells"])
    rows = [[ocr_clean(c) if P.ocr else c for c in r] for r in rows]
    return [hdr_row(roles)] + rows, anchors


def hdr_row(roles):
    names = {"strand": "Strand", "substrand": "Sub strand", "slo": "Specific Learning Outcomes", "experience": "Suggested Learning Experiences", "kiq": "Key Inquiry Question(s)", "lessons": "Number of lessons"}
    return [names.get(r, r) for r in roles]
