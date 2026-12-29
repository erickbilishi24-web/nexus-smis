"""Rows + learned column roles -> Parsed (same structure the rest of the module consumes).

Per table: (1) find the header and classify each header cell with HeaderModel; (2) for every data row decide which cell is
which field - directly by column when the grid is clean, otherwise by a monotone alignment scored with ContentModel
(this is what survives merged cells, empty spacer columns, OCR and missing headers); (3) a small state machine groups rows
into sub-strands, reads the number of lessons and keeps notes (competencies, values, PCIs, links) with their sub-strand."""
import math, re
from .. import extract as X
from . import models

CODE = re.compile(r"^\s*(\d+(?:\.\d+)+)\.?\s*")
LESSON_WORDS = ["lessons?", "periods?", "l[eo]ss?[o0]ns?", "vipindi", "kipindi", "somo", "masomo"]       # extended by training (models/vocab.json)


def _lesson_rx():
    import json, os
    words = list(LESSON_WORDS)
    try: words += [w for w in json.load(open(os.path.join(models.MODEL_DIR, "vocab.json"))).get("lesson_words", [])]
    except Exception: pass
    w = "(?:" + "|".join(dict.fromkeys(words)) + ")"
    return re.compile(r"\(?\s*(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|twelve)\s*" + w + r"\b\s*\)?|\(?\s*" + w + r"\s*[:\-]?\s*(\d{1,2})\b\s*\)?", re.I)


class _Lazy:
    rx = None
    def search(self, t):
        if _Lazy.rx is None: _Lazy.rx = _lesson_rx()
        return _Lazy.rx.search(t)
    def sub(self, r, t):
        if _Lazy.rx is None: _Lazy.rx = _lesson_rx()
        return _Lazy.rx.sub(r, t)


LESS = _Lazy()
NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}
NOTE = X.NOTE_HEAD
ROLE_SET = ("strand", "substrand", "slo", "experience", "kiq")


def lesson_count(*texts):
    for t in texts:
        m = LESS.search(t or "")
        if m:
            v = (m.group(1) or m.group(2) or "").lower(); n = int(v) if v.isdigit() else NUMW.get(v)
            if n and 1 <= n <= 60: return n
    return None


def header_of(rows, hm):
    """-> (n_header_rows, [role or None per column]) or (0, None)."""
    best = (0, None)
    for take in (1, 2):
        if len(rows) < take: break
        n = max(len(r) for r in rows[:take]); cells = []
        for j in range(n):
            cells.append(" ".join((r[j] if j < len(r) else "").strip() for r in rows[:take]).strip())
        if take == 2 and (any(models.CODE.match(c) or len(c.split()) > 4 or LESS.search(c) for c in rows[1]) or not any(c.strip() for c in rows[1])): continue   # 2nd row must look like header text
        roles = []; good = set()
        for c in cells:
            if not c.strip(): roles.append(None); continue
            r, p = hm.predict(c)
            if r != "other" and p >= 0.5 and len(c.split()) <= 12: roles.append(r); good.add(r)
            else: roles.append("other" if len(c.split()) <= 12 else None)
        if len(good) >= 2 and valid_order(schema_order(roles)) and (best[1] is None or len(good) >= len({r for r in best[1] if r and r != "other"})) and len(good & {"slo", "experience", "kiq"}) >= 1 and len(good & set(ROLE_SET)) >= 2:
            best = (take, roles)
    return best


RUBRIC = re.compile(r"\b(exceed|meeting|meets|approach|below)\w*\s+expectation|^\s*(indicators?|level|ability)\b", re.I)


def is_rubric(rows):
    return any(RUBRIC.search(c or "") for r in rows[:3] for c in r)


def cur_note_off(cur):
    if cur is not None: cur["_in_notes"] = False


def looks_like_design(rows, col_roles, cm):
    """A header-less table continues the design table only if its cells read like outcomes / experiences / questions."""
    cells = [c for r in rows[:4] for c in r if (c or "").strip()]
    if not cells: return False
    if cm is None: return len(rows[0]) == len(col_roles)
    P = cm.proba(cells[:12]); hit = sum(1 for p in P if max(p, key=p.get) in ("slo", "experience", "kiq", "note") and max(p.values()) > 0.5)
    return hit >= max(1, len(P) // 4)


def valid_order(order):
    """KICD tables name the strand / sub-strand columns before the outcome / experience / question columns."""
    pos = {r: i for i, r in enumerate(order)}
    left = [pos[r] for r in ("strand", "substrand") if r in pos]; right = [pos[r] for r in ("slo", "experience", "kiq") if r in pos]
    return not left or not right or max(left) < min(right)


def schema_order(col_roles):
    out = []
    for r in col_roles:
        if r in ROLE_SET and r not in out: out.append(r)
    return out


def compact(row):
    return [(j, c) for j, c in enumerate(row) if (c or "").strip()]


def align(cells, order, cm, direct):
    """Monotone assignment of compact cells to schema roles maximising content-model likelihood. cells: [(col, text)]."""
    n, m = len(cells), len(order)
    if n == 0: return {}
    probs = cm.proba([t for _, t in cells]) if cm else [{r: 1.0 / 7 for r in models.CONTENT_ROLES}] * n
    NEG = -1e9
    sc = [[NEG] * m for _ in range(n)]; bk = [[0] * m for _ in range(n)]
    for i in range(n):
        for k in range(m):
            lp = math.log(probs[i].get(order[k], 0) + 1e-4)
            if direct.get(cells[i][0]) == order[k]: lp += 0.7                 # header column agrees: small bonus
            if i == 0: sc[i][k] = lp
            else:
                best, arg = NEG, 0
                for kk in range(k + 1):                                        # same or earlier role (cells may share a role)
                    if sc[i - 1][kk] > best: best, arg = sc[i - 1][kk], kk
                sc[i][k] = best + lp; bk[i][k] = arg
    k = max(range(m), key=lambda x: sc[n - 1][x]); path = [0] * n
    for i in range(n - 1, -1, -1): path[i] = k; k = bk[i][k]
    out = {}
    for (j, t), kk in zip(cells, path): out.setdefault(order[kk], []).append(t)
    return {r: "\n".join(v) for r, v in out.items()}


def assign_row(row, col_roles, order, cm):
    """-> dict role->text, and how it was decided ('direct'/'aligned')."""
    direct = {j: r for j, r in enumerate(col_roles) if r in ROLE_SET}
    cells = compact(row)
    if len(row) == len(col_roles): cells = [(j, t) for j, t in cells if col_roles[j] != "other"]      # columns the header says are not design fields (assessment, remarks...)
    if not cells: return {}, "empty"
    clean = len(row) == len(col_roles) and all(j in direct for j, _ in cells)
    if clean and cm:
        P = cm.proba([t for _, t in cells]); ok = [p.get(direct[j], 0) for (j, _), p in zip(cells, P)]
        if sum(ok) / len(ok) >= 0.3 or len(cells) == 1:
            out = {}
            for j, t in cells: out.setdefault(direct[j], []).append(t)
            return {r: "\n".join(v) for r, v in out.items()}, "direct"
    elif clean:
        out = {}
        for j, t in cells: out.setdefault(direct[j], []).append(t)
        return {r: "\n".join(v) for r, v in out.items()}, "direct"
    return align(cells, order, cm, direct), "aligned"


def tidy(s): return X.tidy(s)


def strand_key(P, code, name):
    """Numbering can restart under another theme (1.1 appears twice): give each distinct strand its own key."""
    name = tidy(name)
    k, i = code, 1
    while k in P.strands and P.strands[k] != name and name:
        i += 1; k = f"{code}~{i}"
    P.strands.setdefault(k, name); return k


def unique_code(P, code):
    seen = {s["code"] for s in P.subs}; k, i = code, 1
    while k in seen: i += 1; k = f"{code}~{i}"
    return k


def split_nested(text):
    """'1.1 My purpose / 1.1.1 Knowing talents (3 lessons)' -> ('1.1.1 Knowing talents (3 lessons)', 'My purpose').
    A deeper numbered line is the real sub-strand; the shallower line above it is its parent topic."""
    t = re.sub(r"\s+", " ", text.strip()); lc = LESS.search(t)
    t = re.split(r"\s\d+\.\d+\.\d+\s*[.,]\s*\d+", t)[0].strip()               # 1.1.1.1 / 1.1.1,1 / 1.2.1 .1 = content inside the sub-strand
    if lc and not LESS.search(t): t += f" ({lc.group(0).strip('() ')})"
    parts = re.split(r"(?<![\d.])(?=\d+\.\d+\.\d+\s)", t)
    parts = [p.strip() for p in parts if p.strip()]
    if len(parts) >= 2 and CODE.match(parts[0]) and not re.match(r"^\d+\.\d+\.\d+", parts[0]):
        return parts[-1], tidy(re.sub(r"^\d+(\.\d+)*\.?\s*", "", LESS.sub("", parts[0]))).strip(" :-–")
    return text, None


def build(tables, meta, hm=None, cm=None, collect=None):
    """tables: [(page_no, printed, rows)] in reading order. Returns (Parsed, stats)."""
    hm = hm or models.header_model(); cm = cm or models.content_model()
    P = X.Parsed(); P.meta.update(meta)
    cur = None; cur_strand = None; strand_idx = 0; sub_idx = {}
    col_roles = None; order = []; last_cols = None
    stats = {"rows": 0, "direct": 0, "aligned": 0, "headers": 0, "layouts": []}
    for page, printed, rows in tables:
        rows = [[(c or "") for c in r] for r in rows if any((c or "").strip() for c in r)]
        if not rows: continue
        n_hdr, roles = header_of(rows, hm)
        if not n_hdr and is_rubric(rows):
            col_roles = None; cur_note_off(cur)
            if collect is not None: collect.extend((c, "other") for r in rows[:6] for c in r if (c or "").strip())
            continue
        if not n_hdr and col_roles is not None and not looks_like_design(rows, col_roles, cm): cur_note_off(cur); col_roles = None; continue
        if n_hdr:
            col_roles = roles; order = schema_order(roles); last_cols = len(roles); stats["headers"] += 1
            stats["layouts"].append(tuple(order)); rows = rows[n_hdr:]
        elif col_roles is None: continue                                   # table before any header was seen: not a design table
        elif max(len(r) for r in rows) != last_cols:                          # continuation with another grid: stay on aligned mode
            pass
        for row in rows:
            first = next((c.strip() for c in row if c.strip()), "")
            if collect is not None and NOTE.match(first): collect.append((" ".join(c for c in row if c.strip()), "note"))
            if NOTE.match(first) or (cur is not None and cur.get("_in_notes") and len(compact(row)) <= 2 and not CODE.match(first) and not _role_text(row, col_roles, order, cm, "substrand")):
                if cur is not None:
                    cur["notes_lines"].extend(X.joined_lines(row)); cur["_in_notes"] = True; cur["page_end"] = page
                continue
            stats["rows"] += 1
            r, how = assign_row(row, col_roles or [], order, cm); stats[how] = stats.get(how, 0) + 1
            if collect is not None and how == "direct" and len(row) == len(col_roles):                 # self-labelled training cells
                for j, t in compact(row):
                    if col_roles[j] in ROLE_SET: collect.append((t, col_roles[j]))
            if not r: continue
            sname = r.get("substrand", "")
            if set(r) == {"strand"} or (set(r) <= {"strand", "substrand"} and not sname.strip() and r.get("strand")):
                t = tidy(r["strand"]); m = CODE.match(t)
                if m: cur_strand = strand_key(P, m.group(1), t[m.end():])
                continue
            parent = None
            if sname.strip():
                sname, parent = split_nested(sname)
                raw = tidy(sname); mc = CODE.match(raw); code = mc.group(1) if mc else None
                nm = tidy(LESS.sub("", raw)); nm = re.sub(r"^\d+(\.\d+)*\.?\s*", "", nm).strip(" :-–")
                new = cur is None or (code and code != cur["code"]) or (not code and nm.lower() != (cur["name"] or "").lower())
                if new and cur is not None and not code and cur.get("_in_notes") is False and False: new = False
                if new:
                    st = tidy(r.get("strand", ""))
                    if parent and st: st = st.rstrip() + (": " if not re.search(r"[:\-]$", st) else " ") + parent
                    elif parent: st = parent
                    if st:
                        ms = CODE.match(st)
                        if ms: cur_strand = strand_key(P, ms.group(1), st[ms.end():])
                        else:
                            known = next((k for k, v in P.strands.items() if v == st), None)
                            if known: cur_strand = known
                            else: strand_idx += 1; cur_strand = strand_key(P, f"{strand_idx}.0", st)
                    elif cur_strand is None: strand_idx += 1; cur_strand = f"{strand_idx}.0"; P.strands[cur_strand] = "(strand not named in design)"
                    sub_idx[cur_strand] = sub_idx.get(cur_strand, 0) + 1
                    code = code or f"{cur_strand.split('.')[0].split('~')[0]}.{sub_idx[cur_strand]}"
                    code = unique_code(P, code)
                    cur = {"code": code, "name": nm, "raw_name": raw, "lessons": lesson_count(raw, r.get("strand", ""), r.get("lessons", "")),
                           "strand_no": cur_strand, "page_start": page, "page_end": page, "printed_start": printed,
                           "slo_cells": [r.get("slo", "")], "exp_cells": [r.get("experience", "")], "kiq_cells": [r.get("kiq", "")], "notes_lines": [], "_in_notes": False,
                           "_assigned": how}
                    if cur["lessons"] is None:
                        cur["lessons"] = lesson_count(r.get("slo", "")[:200], r.get("experience", "")[:100])
                    P.subs.append(cur); continue
            if cur is None: continue
            if cur.get("_in_notes") and not any(r.get(k, "").strip() for k in ("slo", "experience", "kiq")): continue
            cur["_in_notes"] = False
            if "slo" in r: cur["slo_cells"].append(r["slo"])
            if "experience" in r: cur["exp_cells"].append(r["experience"])
            if "kiq" in r: cur["kiq_cells"].append(r["kiq"])
            cur["page_end"] = page
    for c in P.subs:      # some designs print the count inside the block, e.g. "(Vipindi 2)" in the outcomes/experiences column
        if c.get("lessons") is None:
            c["lessons"] = lesson_count(" ".join(c.get("slo_cells") or []), " ".join(c.get("exp_cells") or []))
    drop_noise(P, stats)
    return P, stats


def drop_noise(P, stats):
    """Remove 'sub-strands' that are really fragments: code depth unlike the document's dominant depth, or nothing that reads like an outcome."""
    from collections import Counter
    depth = lambda s: len(s["code"].split("."))
    if not P.subs: return
    dom, cnt = Counter(depth(s) for s in P.subs).most_common(1)[0]
    keep, dropped = [], 0
    for s in P.subs:
        slo = " ".join(s.get("slo_cells") or [])
        reads_like_outcome = bool(re.search(r"by\s+the\s+end|should\s+be\s+able|learner|matokeo|mwanafunzi|\b[a-c]\)", slo, re.I))
        weak = (depth(s) != dom and cnt / len(P.subs) > 0.55) or (not reads_like_outcome and not s.get("lessons") and len(slo.strip()) < 40)
        if weak: dropped += 1
        else: keep.append(s)
    P.subs[:] = keep; stats["dropped_fragments"] = dropped


def _role_text(row, col_roles, order, cm, role):
    r, _ = assign_row(row, col_roles or [], order, cm)
    return r.get(role, "").strip()
