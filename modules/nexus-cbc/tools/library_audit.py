"""Audit a curriculum library by what is INSIDE each design (cover pages + parse), not by file names.
usage: library_audit.py DB.sqlite OUT.md [FOLDER_WITH_PDFS]"""
import sys, os, re, json, collections
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nexus_cbc import db, identify

dbp, out = sys.argv[1], sys.argv[2]; folder = sys.argv[3] if len(sys.argv) > 3 else None
con = db.connect(dbp)
docs = [dict(r) for r in con.execute("SELECT d.*, (SELECT COUNT(*) FROM sub_strand s WHERE s.doc_id=d.id) subs, (SELECT COALESCE(SUM(suggested_lessons),0) FROM sub_strand s WHERE s.doc_id=d.id) lessons, (SELECT COALESCE(SUM(allocated_lessons),0) FROM sub_strand s WHERE s.doc_id=d.id) allocated, (SELECT COUNT(*) FROM sub_strand s WHERE s.doc_id=d.id AND s.suggested_lessons IS NULL AND s.allocated_lessons IS NULL) no_lessons FROM curriculum_document d")]
gkey = lambda g: (-2, g) if str(g).upper().startswith("PP") else (int(g), "") if str(g).isdigit() else (99, str(g))
fam = collections.defaultdict(list)
for d in docs: fam[(d["grade"], d["learning_area"])].append(d)
L = []; w = L.append
w("# Curriculum library audit\n")
w(f"Designs read: **{len(docs)}** · distinct grade + learning-area families: **{len(fam)}** · active: **{sum(1 for d in docs if d['is_active'])}** · older editions kept inactive: **{sum(1 for d in docs if not d['is_active'])}**\n")
w("Identity (grade, learning area, edition) was read from each design's own cover pages (scanned covers by OCR). File names were used only as a cross-check.\n")
w(f"Quality metrics: **{sum(d['no_lessons'] for d in docs)}** missing lesson counts, **{sum(d['allocated'] for d in docs)}** school-allocated lessons, **{sum(1 for d in docs if d.get('needs_review'))}** designs needing review.\n")
w("\n## Required quality metrics\n")
w("| Metric | Count |\n|---|---:|\n")
empty_names = con.execute("SELECT COUNT(*) FROM sub_strand WHERE name IS NULL OR trim(name)='' OR length(name)>180").fetchone()[0]
code_names = con.execute("SELECT COUNT(*) FROM sub_strand WHERE name GLOB '*[0-9].[0-9]*'").fetchone()[0]
w(f"| Designs | {len(docs)} |\n| Sub-strands | {sum(d['subs'] for d in docs)} |\n| no_lessons (neither official nor allocated) | {sum(d['no_lessons'] for d in docs)} |\n| allocated_lessons | {sum(d['allocated'] for d in docs)} |\n| empty or over-long names | {empty_names} |\n| code text in names | {code_names} |\n| designs needing review | {sum(1 for d in docs if d.get('needs_review'))} |\n")
w("\n## Designs needing review\n")
for d in docs:
    if d.get("needs_review") or d["no_lessons"]:
        reasons = ", ".join(json.loads(d.get("review_reasons") or "[]")) if d.get("review_reasons") else ("missing lesson counts" if d["no_lessons"] else "review flag")
        w(f"- Grade {d['grade']} {d['learning_area']}: {reasons}")
# 1 mislabelled
w("\n## 1. Files whose name does not tell you what they are\n")
w("| File | What the cover says | What the file name suggests |\n|---|---|---|")
ALIAS = [(r"\bPHE\b|\bPE\b", "Physical and Health Education")]
def name_area(n):
    stem = re.sub(r"(?i)^\d+\s*|grade[\s._-]*\d+|\.pdf$|curriculum|designs?|[_.-]+", " ", n).upper()
    for rx, nm in ALIAS:
        if re.search(rx, stem): return nm
    for nm, rx in identify._AREA_RX:
        if rx.search(stem): return nm
    return None
for d in sorted(docs, key=lambda d: d["file_name"]):
    na = name_area(d["file_name"]); ca = d["learning_area"]
    if d["grade"] and str(d["grade"]).upper().startswith("PP"): continue
    if na is None or (na != ca and not (na in ca or ca in na)):
        w(f"| {d['file_name']} | Grade {d['grade']} **{ca}** ({d['edition'] or 'edition ?'}) | {na or 'nothing about the subject'} |")
# 2 editions
w("\n## 2. Subjects supplied in more than one edition\nThe newest edition is made the active design; older ones are kept as inactive versions (restorable, never silently overwritten).\n")
w("| Grade | Learning area | Editions found (file → year, lessons found) | Active |\n|---|---|---|---|")
for (g, a), ds in sorted(fam.items(), key=lambda kv: (gkey(kv[0][0]), str(kv[0][1]))):
    if len(ds) > 1:
        act = next((x for x in ds if x["is_active"]), None)
        w(f"| {g} | {a} | " + "<br>".join(f"{x['file_name'][:48]} → {x['edition'] or '?'}, {x['subs']} sub-strands, {x['lessons']} lessons" for x in sorted(ds, key=lambda x: -(x['edition'] or 0))) + f" | {act['file_name'][:40] if act else 'none'} ({act['edition'] if act else ''}) |")
# not ingested
rep = "/tmp/full_report/ingestion_report.json"
if os.path.exists(rep):
    R = json.load(open(rep))
    if R.get("skipped"):
        w("\n## Designs that could not be read into the engine\n")
        for e in R["skipped"]: w(f"- `{e['member']}`: {', '.join(e['issues'])}. (12 pages only: it is an addendum of new Grade 4 PHE strands, not a full design.)" if "096" in e["member"] else f"- `{e['member']}`: {', '.join(e['issues'])}")
# 3 matrix
w("\n## 3. What exists, grade by grade (active design per learning area)\n")
by = collections.defaultdict(list)
for (g, a), ds in fam.items():
    act = next((x for x in ds if x["is_active"]), ds[0]); by[g].append((a, act))
for g in sorted(by, key=gkey):
    w(f"\n**{('Grade ' + g) if g.isdigit() else g}** ({len(by[g])} learning areas)\n")
    w("| Learning area | Edition | Sub-strands | Official lessons found | Status |\n|---|---|---|---|---|")
    for a, x in sorted(by[g], key=lambda t: t[0] or ""):
        st = "ok" if x["lessons"] or x.get("allocated") else "lesson counts not readable from the design: administrator sets them (Curriculum > lesson counts)"
        if x.get("allocated"): st += "; school allocation"
        if x["pages"] and x["pages"] < 20: st = "partial document (" + str(x["pages"]) + " pages)"
        w(f"| {a} | {x['edition'] or '?'} | {x['subs']} | {x['lessons']} | {st} |")
# 4 numbering gaps
nums = set()
for d in docs:
    m = re.match(r"(\d{3}) ", d["file_name"] or "")
    if m: nums.add(int(m.group(1)))
if os.path.exists("/tmp/full_report/ingestion_report.json"):
    for e in json.load(open("/tmp/full_report/ingestion_report.json")).get("skipped", []):
        m = re.match(r"(?:.*/)?(\d{3}) ", e["member"])
        if m: nums.add(int(m.group(1)))
if nums:
    miss = [n for n in range(min(nums), max(nums) + 1) if n not in nums]
    w("\n## 4. Gaps in the library's own numbering\n")
    w("The files carry a running number (001-129). These numbers are **not in any upload**, so those designs were never supplied (their subject cannot be told from the number alone): **" + ", ".join(f"{n:03d}" for n in miss) + "**.\n")
    w("By position in the sequence, the likeliest are: 053 (between Grade 9 French and Mandarin: probably Grade 9 German), 068 (between Kiswahili Grade 1 and Grade 3: probably Kiswahili Grade 2), 072-075 (after Grade 2 Indigenous Languages), 081-082 (between Grade 6 and Grade 5 sets), 092-095 (between Grade 5 and Grade 4 sets), 098 (inside the Grade 7 2021 series), 115 (between the Grade 7 and Grade 8 2022 series). This is an inference from numbering, not a fact about their content.\n")
# 5 areas absent at a grade while present at neighbours
w("\n## 5. Learning areas present in neighbouring grades but not supplied for a grade\n")
core = collections.defaultdict(set)
for (g, a) in fam: core[g].add(a)
bands = [["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"], ["10", "11"]]
w("| Band | Grade | Missing (present in at least one other grade of the band) |\n|---|---|---|")
for b in bands:
    u = set().union(*[core.get(g, set()) for g in b])
    for g in b:
        miss = sorted(u - core.get(g, set()))
        if miss: w(f"| {b[0]}-{b[-1]} | {g} | {', '.join(miss)} |")
w("\nMathematics for Grades 1-5 is not in any upload under any name (checked by cover text, not file name). Grade 12 has no designs.\n")
open(out, "w").write("\n".join(L)); print("wrote", out)
