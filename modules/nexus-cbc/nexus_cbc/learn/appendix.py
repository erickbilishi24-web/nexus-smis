"""Appendix 'Suggested learning resources' reader.

KICD designs list learning resources in an appendix, in one of two layouts:
 (A) a table with Strand | Sub strand | Suggested resources | Suggested assessment | Non-formal activities  -> resources per sub-strand;
 (B) a plain area-wide list (often 'Non-digital' / 'Digital' columns)                                         -> resources for the whole learning area.
Both are read from the design's own pages; nothing is invented. Returns {"rows": [...], "area_list": [...]}."""
import re
import pdfplumber

HEAD = re.compile(r"^\s*(?:APPENDIX|KIAMBATISHO)\s*(?:(?:\d+|I{1,3}|[A-C])\b)?\s*:?.*(?:RESOURCE|VIFAA|LEARNING\s*$|SUGGESTED\s+LEARNING)", re.I)
END = re.compile(r"^\s*(?:APPENDIX|KIAMBATISHO)\s*(?:\d+|I{1,3}|[A-C])\b", re.I)
INLINE = re.compile(r"(?:suggested\s+)?(?:teaching\s*/\s*)?learning\s+resources?\s*:\s*(.+?)(?=\n\s*\n|\n\s*(?:[A-Z][A-Za-z/ ]{3,40}:|\d+\.\d)|$)", re.I | re.S)


def inline(path, p0, p1):
    """Resources written inside a sub-strand's own pages ("Suggested learning resources: ...", used by the Pre-Primary designs)."""
    import pdfplumber
    out = []
    cache = inline.__dict__.setdefault("_c", {})
    if path not in cache:
        cache.clear()
        with pdfplumber.open(path) as pdf: cache[path] = [(pg.extract_text() or "") for pg in pdf.pages]
    pages = cache[path]
    if True:
        for i in range(max(0, (p0 or 1) - 1), min(len(pages), (p1 or p0 or 1))):
            t = pages[i]
            for m in INLINE.finditer(t):
                x = re.sub(r"[\uf0b7\u25cf\u2022]", ",", _t(m.group(1))).strip(" ,.;")
                if len(x) > 3: out.append(x)
    seen = []; [seen.append(x) for x in out if x not in seen]
    return "; ".join(seen)[:400]


def clean(x):
    """Drop web addresses and page furniture that sit inside a resource list (the resource itself is kept, e.g. 'Digital resources')."""
    x = re.sub(r"(?:@\s*)?(?:https?://|www\.)\s*[\w\-./ ]*?\.(?:ke|com|org|go\.ke|ac\.ke)\b\S*", "", x or "")
    x = re.sub(r"(Property of the Government|Not for Sale|Page\s*\|)", "", x, flags=re.I)
    x = re.sub(r"(?:@\s*)?(?:https?://|www\.)\S*", "", x)
    return re.sub(r"\s{2,}", " ", x).strip(" ,;•")


def _t(c): return re.sub(r"\s+", " ", (c or "").replace("\n", " ")).strip()


def _role(h):
    h = h.lower()
    if "resource" in h or "vifaa" in h: return "resources"
    if "assess" in h or "tathmini" in h: return "methods"
    if ("non" in h and "formal" in h) or "isiyo rasmi" in h or "nje ya" in h: return "nonformal"
    if re.match(r"sub|kijisehemu|sehemu ndogo", h): return "sub"
    if "strand" in h or h.startswith("mada") or h.startswith("sehemu"): return "strand"
    return None


def _split_items(text):
    out = []
    for p in re.split(r",|;|\u2022|\u25cf|\n", text or ""):
        p = re.sub(r"\s+", " ", p).strip(" .-")
        if 2 <= len(p) <= 70: out.append(p[:1].upper() + p[1:])
    return out


def read(path, scan_from=0.55):
    rows, area, start = [], [], None
    with pdfplumber.open(path) as pdf:
        n = len(pdf.pages); first = int(n * scan_from)
        # locate the heading page(s), from the back
        texts = {}
        for i in range(first, n):
            texts[i] = pdf.pages[i].extract_text() or ""
        for i in sorted(texts):
            if any(HEAD.match(l) for l in texts[i].splitlines()):
                start = i
        if start is None: return {"rows": [], "area_list": []}
        stop = n
        for i in range(start, n):
            ls = texts.get(i, "").splitlines()
            heads = [k for k, l in enumerate(ls) if END.match(l)]
            later = [k for k in heads if not HEAD.match(ls[k]) and (i > start or k > min([j for j, l in enumerate(ls) if HEAD.match(l)] or [0]))]
            if later: stop = i + 1; break
        cols, cur_strand, last = None, "", None
        for i in range(start, stop):
            pg = pdf.pages[i]
            for tb in pg.extract_tables() or []:
                for r in tb:
                    cells = [_t(c) for c in r]
                    if not any(cells): continue
                    roles = [_role(c) for c in cells]
                    if "resources" in roles and ("sub" in roles or "strand" in roles):
                        cols = roles; continue
                    if cols is None or len(cells) != len(cols): continue
                    d = {cols[k]: cells[k] for k in range(len(cols)) if cols[k]}
                    if d.get("strand"): cur_strand = d["strand"]
                    if d.get("sub") or (d.get("strand") and "sub" not in cols):
                        last = {"strand": cur_strand, "sub": d.get("sub", ""), "resources": d.get("resources", ""), "methods": d.get("methods", ""), "nonformal": d.get("nonformal", "")}
                        rows.append(last)
                    elif last:
                        for k in ("resources", "methods", "nonformal"):
                            if d.get(k): last[k] = (last[k] + " " + d[k]).strip()
        if not rows:                                           # layout (B): plain lists
            items = []
            for i in range(start, stop):
                for l in (texts.get(i) or pdf.pages[i].extract_text() or "").splitlines():
                    if HEAD.match(l) or END.match(l) or re.search(r"Property of the Government|Not for Sale|Page\s*\|", l, re.I): continue
                    if re.fullmatch(r"\s*(non[- ]?digital|digital)(\s+(non[- ]?digital|digital))?\s*", l, re.I): continue
                    l = re.sub(r"[\uf000-\uf8ff\u2022\u25cf\u25aa\u2023]", "|", l)
                    for part in re.split(r"\||\s{3,}", l.strip()):
                        part = part.strip(" |-")
                        if 2 <= len(part) <= 60 and not re.search(r"^(resources?|appendix)\b", part, re.I): items.append(part[:1].upper() + part[1:])
            seen = set(); area = [x for x in items if not (x.lower() in seen or seen.add(x.lower()))]
    return {"rows": rows, "area_list": area}


def match(rows, strand_name, sub_name):
    """Best appendix row for a sub-strand: a row for the sub-strand itself, else the row of its strand."""
    import difflib
    best, sc = None, 0.0
    for a in rows:
        if not a["sub"]: continue
        r = difflib.SequenceMatcher(None, sub_name.lower(), a["sub"].lower()).ratio()
        if sub_name.lower() in a["sub"].lower() or a["sub"].lower() in sub_name.lower(): r = max(r, 0.9)
        if r > sc: best, sc = a, r
    if best and sc >= 0.72 and best["resources"]: return best
    nm = re.sub(r"^[\d.\s]+", "", strand_name or "").lower()
    for a in rows:
        if a["sub"] or not a["resources"]: continue
        st = re.sub(r"^[\d.\s]+", "", a["strand"] or "").lower()
        if nm and st and (nm in st or st in nm or difflib.SequenceMatcher(None, nm, st).ratio() >= 0.75): return a
    return None


def apply(P, path):
    """Fill P's sub-strand resources from the appendix when the parser did not; returns how many sub-strands got resources."""
    import difflib
    A = read(path)
    if A["area_list"]: P.meta["area_resources"] = A["area_list"][:60]
    got = 0
    for s in P.subs:
        if (s.get("appendix") or {}).get("resources"): continue
        best = match(A["rows"], P.strands.get(s.get("strand_no"), ""), s["name"])
        if best:
            s["appendix"] = {"methods": best["methods"], "resources": clean(best["resources"]), "nonformal": best["nonformal"], "match": 1.0}; got += 1
    return got


def backfill(con, root, only_missing=True, log=print):
    """Re-read the appendix of already-ingested designs (found by file name under `root`) and fill sub-strand resources / area-wide lists.
    Existing teachable units keep the resources they were made with: regenerate units (replace) to pick the new resources up."""
    import os, json, difflib
    index = {}
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.lower().endswith(".pdf"): index.setdefault(f, os.path.join(dp, f))
    done = 0
    for d in con.execute("SELECT id,file_name,grade,learning_area FROM curriculum_document").fetchall():
        path = index.get(d["file_name"])
        if not path: continue
        if False and only_missing and con.execute("SELECT COUNT(*) FROM sub_strand WHERE doc_id=? AND COALESCE(resources,'')!=''", (d["id"],)).fetchone()[0] > 0: continue
        try: A = read(path)
        except Exception as e: log(f"{d['file_name']}: {e}"); continue
        subs = con.execute("SELECT s.id,s.name,COALESCE(st.name,'') AS strand FROM sub_strand s LEFT JOIN strand st ON st.id=s.strand_id WHERE s.doc_id=?", (d["id"],)).fetchall(); n = 0
        for s in subs:
            best = match(A["rows"], s["strand"], s["name"])
            if best:
                con.execute("UPDATE sub_strand SET resources=?, assessment_methods=COALESCE(NULLIF(assessment_methods,''),?), non_formal=COALESCE(NULLIF(non_formal,''),?) WHERE id=?", (clean(best["resources"]), best["methods"], best["nonformal"], s["id"])); n += 1
        for s in con.execute("SELECT id,pdf_page_start a,pdf_page_end b FROM sub_strand WHERE doc_id=? AND COALESCE(resources,'')=''", (d["id"],)).fetchall():
            try: x = inline(path, s["a"], s["b"])
            except Exception: x = ""
            x = clean(x)
            if x: con.execute("UPDATE sub_strand SET resources=? WHERE id=?", (x, s["id"])); n += 1
        if A["area_list"]: con.execute("UPDATE curriculum_document SET area_resources=? WHERE id=?", (json.dumps(A["area_list"][:60]), d["id"]))
        log(f"{d['grade']}|{d['learning_area']}: {n}/{len(subs)} sub-strands, area list {len(A['area_list'])}"); done += 1
    con.commit(); return done
