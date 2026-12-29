"""Orchestration: read -> (ruled tables | projected tables) -> assemble -> score -> choose the best parse."""
import os, re
from .. import extract as X
from . import reader, assemble, models


def cover_meta(info, file_name, pages, path=None):
    """Grade + learning area + edition from the design's own cover pages (identify.py); the legacy reader is only a fallback."""
    from .. import identify
    class _P:
        def __init__(s, t): s.t = t
        def extract_text(s): return s.t
    class _Pdf:
        def __init__(s, t): s.pages = [_P(t)] + [_P("")]
    txt = info.get("title_text", "")
    grade, area, ver = X.read_cover(_Pdf(txt), file_name)
    ctext = txt
    if path:
        try: ctext = identify.cover_text(path, force_ocr=len(txt.strip()) < 60)
        except Exception: ctext = txt
    idn = identify.identify(ctext, file_name)
    if idn["learning_area"]: area = idn["learning_area"]            # canonical, cover-based name; the legacy reader only supplies a name when the cover is unfamiliar
    if idn["grade"] and idn["source"]["grade"] == "cover": grade = idn["grade"]
    if not ver and idn["edition"]: ver = str(idn["edition"])
    return {"grade": grade, "learning_area": area, "version": ver, "pages": info["pages"], "area_identified": bool(idn["learning_area"]), "grade_identified": idn["source"]["grade"] == "cover", "edition": idn["edition"], "combined_grades": idn["combined_grades"], "cover_notes": idn["notes"]}


def tables_of(pages):
    """Ruled tables where the PDF has them, projected tables for scanned/borderless pages. -> [(page, printed, rows)], projected_pages"""
    out = []; hint = None; proj = 0
    for P in pages:
        if P.tables:
            for t in P.tables: out.append((P.n, P.printed, t["rows"]))
        elif P.words:
            rows, anchors = reader.project_tables(P, hint)
            if anchors: hint = anchors
            if rows: out.append((P.n, P.printed, rows)); proj += 1
    return out, proj


def score(P):
    """0..1 plausibility of a parse: how many sub-strands carry every field a document generator needs."""
    if not P.subs: return 0.0
    ok = 0
    for s in P.subs:
        slos = [x for x in (s.get("slo_cells") or []) if (x or "").strip()]; exps = [x for x in (s.get("exp_cells") or []) if (x or "").strip()]
        ok += (1 if s.get("lessons") else 0) * 0.4 + (0.3 if slos else 0) + (0.3 if exps else 0)
    return round(ok / len(P.subs), 3)


def parse_learned(path, file_name=None, ocr=True):
    file_name = file_name or os.path.basename(path)
    info, pages = reader.read_pdf(path, ocr=ocr)
    meta = cover_meta(info, file_name, pages, path)
    tabs, proj = tables_of(pages)
    P, stats = assemble.build(tabs, meta)
    for s in P.subs: X.finalize_sub(s, P, bool(meta.get("learning_area") and re.search(r"math", meta["learning_area"], re.I)))
    X.attach_rubrics(P); X.attach_appendix(P)
    if info["scanned_pages"]: P.flags.append(("warning", "ocr_used", f"{len(info['scanned_pages'])} scanned page(s) were read with OCR - verify wording against the printed design", None, None))
    P.meta["parser"] = "learned"; P.meta["stats"] = stats; P.meta["ocr_pages"] = len(info["scanned_pages"]); P.meta["projected_pages"] = proj
    return P


# --------------------------------------------------------------------------- layout memory
def remember_layout(P, file_name):
    """Keep a fingerprint of every layout the engine has met, so a brand-new layout is reported (and can be reviewed once)."""
    import json, time
    stats = P.meta.get("stats") or {}; lay = stats.get("layouts") or []
    if not lay: return None, False
    from collections import Counter
    top = Counter(lay).most_common(1)[0][0]
    key = "|".join(top) + f"|ocr={bool(P.meta.get('ocr_pages'))}"
    path = os.path.join(models.MODEL_DIR, "layouts.json"); mem = {}
    try: mem = json.load(open(path))
    except Exception: pass
    new = key not in mem
    e = mem.setdefault(key, {"roles": list(top), "ocr": bool(P.meta.get("ocr_pages")), "seen": 0, "examples": [], "first_seen": time.strftime("%Y-%m-%d")})
    e["seen"] += 1
    if file_name not in e["examples"] and len(e["examples"]) < 8: e["examples"].append(file_name)
    try: os.makedirs(models.MODEL_DIR, exist_ok=True); json.dump(mem, open(path, "w"), indent=1)
    except OSError: pass
    return key, new


def ensure_unique(P):
    """Sub-strand codes must be unique within a design (numbering can restart under a new theme)."""
    seen = {}
    for s in P.subs:
        c = s["code"]
        if c in seen:
            seen[c] += 1; s["code"] = f"{c}~{seen[c]}"; P.flags.append(("info", "code_repeated", f"Code {c} appears again in the design; kept as {s['code']}", s.get("page_start"), s["code"]))
        else: seen[c] = 1


def parse_any(path, file_name=None):
    """The single entry point the ingestion pipeline uses. Runs the original KICD parser and the learned engine and keeps the
    better-scoring one; every result carries its confidence, which parser produced it and whether the layout was new."""
    file_name = file_name or os.path.basename(path)
    # Senior School picture-only KICD printouts need the dedicated OCR/table reader.
    from .. import g11
    try:
        if g11.is_picture_design(path):
            Q = g11.parse(path, file_name)
            if len(Q.subs) >= 3:
                ensure_unique(Q)
                return Q
    except Exception:
        pass
    legacy = None
    try: legacy = X.parse_pdf(path, file_name)
    except Exception: legacy = None
    ls = score(legacy) if legacy is not None else 0.0
    L = parse_learned(path, file_name); lscore = score(L)
    def worth(P, sc):  # coverage that is actually usable: confidence x official lessons found
        return sc * sum(int(s.get("lessons") or 0) for s in P.subs) if P is not None else -1
    wl, wg = worth(L, lscore), worth(legacy, ls)
    best = L if (wl, len(L.subs)) > (wg, len(legacy.subs) if legacy is not None else 0) else legacy
    best.meta["confidence"] = lscore if best is L else ls
    best.meta["parser"] = best.meta.get("parser") if best is L and best.meta.get("parser") else ("learned" if best is L else "kicd-rules")
    if best is L:
        key, new = remember_layout(L, file_name)
        if new: L.flags.append(("warning", "new_layout", "This design uses a layout the engine had not met before; it was read with learned rules - check the review list once", None, None))
    if best.meta["confidence"] < 0.8: best.flags.append(("warning", "low_confidence", f"Extraction confidence {best.meta['confidence']}: review flagged sub-strands before generating documents", None, None))
    cm = cover_meta({"title_text": "", "pages": best.meta.get("pages")}, file_name, best.meta.get("pages"), path)    # identity comes from the cover pages, whichever parser read the tables
    if cm.get("area_identified"): best.meta["learning_area"] = cm["learning_area"]
    if cm.get("grade_identified"): best.meta["grade"] = cm["grade"]
    for k in ("edition", "combined_grades", "cover_notes"):
        if cm.get(k): best.meta[k] = cm[k]
    if not best.meta.get("version") and cm.get("version"): best.meta["version"] = cm["version"]
    try:                                                       # learning resources from the design's own appendix (per sub-strand or area-wide)
        from . import appendix as APP
        APP.apply(best, path)
    except Exception as e:
        best.flags.append(("info", "appendix_unreadable", f"Appendix of suggested learning resources could not be read: {str(e)[:80]}", None, None))
    ensure_unique(best)
    return best
