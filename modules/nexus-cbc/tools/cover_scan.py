"""Identify every curriculum PDF by its own cover/first pages (not its file name). Usage: cover_scan.py ROOT OUT.json"""
import sys, os, re, json, glob, hashlib
import pdfplumber
root, out = sys.argv[1], sys.argv[2]
res = []
for p in sorted(glob.glob(os.path.join(root, "**/*.pdf"), recursive=True) + glob.glob(os.path.join(root, "**/*.PDF"), recursive=True)):
    r = {"path": os.path.relpath(p, root), "sha": hashlib.sha256(open(p, "rb").read()).hexdigest()[:16], "size": os.path.getsize(p)}
    try:
        with pdfplumber.open(p) as pdf:
            r["pages"] = len(pdf.pages); txt = []
            for pg in pdf.pages[:6]: txt.append((pg.extract_text() or ""))
            r["cover"] = "\n".join(txt)[:2500]
    except Exception as e: r["err"] = repr(e)[:150]
    res.append(r)
json.dump(res, open(out, "w"))
print(len(res))
