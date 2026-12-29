"""Train / retrain the layout models.

  python -m nexus_cbc.learn.train corpus <dir-or-zip> ...   bootstrap from curriculum designs (self-labelling, then 2nd round on all layouts)
  python -m nexus_cbc.learn.train correct <corrections.json> add teacher/admin corrections (header->role, cell->role) and retrain
  python -m nexus_cbc.learn.train report                   show what the models know

Self-labelling: header cells are classified by HeaderModel; cells of tables whose grid is clean inherit their column's role.
Those labelled cells train ContentModel, which then lets the next round read messy tables (merged columns, OCR) that the
header alone could not. Each round is checked on held-out cross-validation and logged."""
import glob, json, os, sys, tempfile, zipfile
from . import models, seed, reader, engine, assemble
from .. import extract as X


def find_pdfs(paths):
    out = []; tmp = tempfile.mkdtemp(prefix="nexus_train_")
    for p in paths:
        if p.lower().endswith(".zip"):
            with zipfile.ZipFile(p) as z: z.extractall(os.path.join(tmp, os.path.basename(p)))
            out += glob.glob(os.path.join(tmp, os.path.basename(p), "**", "*.pdf"), recursive=True)
        elif os.path.isdir(p): out += glob.glob(os.path.join(p, "**", "*.pdf"), recursive=True)
        elif p.lower().endswith(".pdf"): out.append(p)
    return sorted(out)


def harvest(pdf, hm, cm, collect, headers):
    """Read one PDF, collect labelled cells + every header wording seen (with the role the model gave it and its confidence)."""
    try: info, pages = reader.read_pdf(pdf, ocr=True)
    except Exception as e:
        print("  unreadable:", os.path.basename(pdf), e); return None
    tabs, _ = engine.tables_of(pages)
    for pg, pr, rows in tabs:
        n, roles = assemble.header_of(rows, hm)
        if n:
            for j, r in enumerate(roles):
                txt = " ".join((rw[j] if j < len(rw) else "").strip() for rw in rows[:n]).strip()
                if r and txt: headers.append((txt, r))
    meta = engine.cover_meta(info, os.path.basename(pdf), pages)
    P, stats = assemble.build(tabs, meta, hm, cm, collect=collect)
    return P, stats


def corpus(paths, rounds=2, verbose=True):
    pdfs = find_pdfs(paths); hm = models.header_model(); cm = models.content_model(); log = {}
    for rnd in range(1, rounds + 1):
        collect = []; headers = []
        for f in pdfs:
            h = harvest(f, hm, cm, collect, headers)
            if verbose and h: print(f"  round {rnd}: {os.path.basename(f)[:50]:50} subs={len(h[0].subs):3} direct={h[1].get('direct', 0)} aligned={h[1].get('aligned', 0)}")
        # keep only the labels that are plausible for their role (guards against a header mistake teaching the wrong thing)
        ex = [(t, r) for t, r in collect if t.strip()]
        base = [(t, "other") for t in ["Page 1", "Acknowledgements", "Foreword", "Table of contents", "Preface", "Appendix"] * 3]
        cm = models.ContentModel().fit(ex + base)
        taught = [e for e in getattr(models.header_model(), "_examples", []) if e not in set((t, r) for r, ts in seed.HEADERS.items() for t in ts)]
        hex_ = [(t, r) for r, ts in seed.HEADERS.items() for t in ts] + taught + [(t, r) for t, r in headers if len(t.split()) <= 8]
        hm = models.HeaderModel().fit(hex_)
        log = {"round": rnd, "documents": len(pdfs), "content_examples": len(ex), "content_cv": cm.cv, "header_examples": len(hex_), "header_cv": hm.cv}
        if verbose: print(" ", log)
        models.save(hm, cm, log)
    return log


def correct(path):
    """corrections.json: {"headers": [["Keying questions", "kiq"], ...], "cells": [["By the end of ...", "slo"], ...]}"""
    c = json.load(open(path)); hm = models.header_model(); cm = models.content_model()
    if c.get("lesson_words"):
        vp = models._path("vocab.json"); v = {}
        try: v = json.load(open(vp))
        except Exception: pass
        v["lesson_words"] = sorted(set(v.get("lesson_words", [])) | set(c["lesson_words"])); os.makedirs(models.MODEL_DIR, exist_ok=True); json.dump(v, open(vp, "w"), indent=1)
        assemble._Lazy.rx = None
    old = getattr(hm, "_examples", None) or [(t, r) for r, ts in seed.HEADERS.items() for t in ts]
    hex_ = old + [tuple(x) for x in c.get("headers", [])]
    hm = models.HeaderModel().fit(hex_)
    if c.get("cells") and cm is not None:
        old = getattr(cm, "_examples", [])
        cm = models.ContentModel().fit(old + [tuple(x) for x in c["cells"]])
    models.save(hm, cm, {"corrections": len(c.get("headers", [])) + len(c.get("cells", []))})


def report():
    hm = models.header_model(); cm = models.content_model()
    print("header model:", hm.n, "examples, cv", hm.cv); print("content model:", getattr(cm, "n", None), "examples, cv", getattr(cm, "cv", None))
    try: print(open(models._path("training_log.json")).read()[-800:])
    except Exception: pass


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    if cmd == "corpus": corpus(sys.argv[2:])
    elif cmd == "correct": correct(sys.argv[2])
    else: report()
