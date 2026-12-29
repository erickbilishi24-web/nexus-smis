"""Map the ordered approved teachable units of a learning area onto terms, weeks and timetable lessons."""
from . import curriculum


def ordered_units(con, doc_id, approved_only=False):
    out = []
    for ctx in curriculum.sub_strands(con, doc_id):
        for u in curriculum.units(con, ctx["id"], "APPROVED" if approved_only else None):
            out.append((ctx, u))
    return out


def term_slice(all_units, school, term, term_plan=None):
    """Default plan: fill terms 1..3 in curriculum order by teaching capacity.
    term_plan may override: {term: [sub_strand_code, ...]} (a school's own distribution)."""
    if term_plan and term in term_plan:
        codes = set(term_plan[term])
        return [x for x in all_units if x[0]["code"] in codes]
    caps = [len(school.weeks(t)) * school.lessons_per_week for t in (1, 2, 3)]
    start = sum(caps[:term - 1]); end = start + caps[term - 1]
    return all_units[start:end]


def place(units_slice, school, term):
    """Return rows: dict(wk, lsn, ctx, unit, first_of_week). Lessons are numbered within the week."""
    weeks = school.weeks(term)
    rows = []
    per = school.lessons_per_week
    for i, (ctx, u) in enumerate(units_slice):
        wi, li = divmod(i, per)
        if wi >= len(weeks): break
        rows.append({"wk": weeks[wi], "lsn": li + 1, "ctx": ctx, "unit": u, "first_of_week": li == 0})
    return rows


# ---------------------------------------------------------------- v0.5: weeks, half-term, capacity, surplus
class CoverageWarning(ValueError):
    """The official lessons do not fit the available teaching lessons. Carries the full coverage report for review."""
    def __init__(self, coverage): super().__init__(coverage["warnings"][0] if coverage.get("warnings") else "coverage warning"); self.coverage = coverage


def teaching_weeks(weeks, half_term, teach_in_half_term=False):
    return [w for w in range(1, int(weeks) + 1) if teach_in_half_term or w != half_term]


def shares(total, caps):
    """Share the teachable units over the terms in proportion to each term's teaching lessons (so a 9-week term carries less than a 14-week one),
    in curriculum order, never more than a term can teach. If the year is too short every term is filled and the shortfall is reported."""
    caps = list(caps); cap_sum = sum(caps)
    if cap_sum == 0: return [0] * len(caps)
    if total >= cap_sum: return caps
    raw = [total * c / cap_sum for c in caps]; out = [min(int(r), c) for r, c in zip(raw, caps)]
    order = sorted(range(len(caps)), key=lambda i: (-(raw[i] - int(raw[i])), i))
    left = total - sum(out)
    while left > 0:
        moved = False
        for i in order:
            if left and out[i] < caps[i]: out[i] += 1; left -= 1; moved = True
        if not moved: break
    return out


def coverage(all_units, term, calendars, weeks, half_term, lpw, teach_in_half_term=False, official_total=None):
    """Capacity arithmetic shown before a scheme is generated. `calendars` = {term: {"weeks":n,"half_term_week":w}} for the other terms (the engine
    supplies the official Ministry calendar); the units are shared over the three terms in proportion to their teaching lessons."""
    assumptions, caps = [], {}
    for t in (1, 2, 3):
        if t == int(term): w, h = int(weeks), half_term
        elif t in calendars: w, h = calendars[t]["weeks"], calendars[t].get("half_term_week")
        else: w, h = int(weeks), half_term; assumptions.append(f"Term {t} calendar not available - assumed the same as term {term} ({w} weeks)")
        caps[t] = len(teaching_weeks(w, h, teach_in_half_term if t == int(term) else False)) * lpw
    units_total = len(all_units)
    sh = shares(units_total, [caps[1], caps[2], caps[3]])
    start = sum(sh[:int(term) - 1]); in_term = sh[int(term) - 1]
    off = official_total if official_total is not None else units_total
    year_cap = sum(caps.values())
    c = {"term": int(term), "weeks_in_term": int(weeks), "half_term_week": half_term, "teach_in_half_term": bool(teach_in_half_term),
         "instructional_weeks": len(teaching_weeks(weeks, half_term, teach_in_half_term)), "lessons_per_week": lpw,
         "term_capacity": caps[int(term)], "units_in_term": in_term, "official_lessons_total": off, "teachable_units_total": units_total,
         "year_capacity": year_cap, "units_before_term": min(start, units_total), "units_after_term": max(0, units_total - start - in_term),
         "units_per_term": sh, "term_capacities": [caps[1], caps[2], caps[3]],
         "surplus_lessons_in_term": max(0, caps[int(term)] - in_term), "shortfall_year": max(0, off - year_cap), "surplus_year": max(0, year_cap - off),
         "assumptions": assumptions, "warnings": []}
    if c["shortfall_year"]:
        c["warnings"].append(f"The curriculum needs {off} lessons but only {year_cap} teaching lessons are available this year ({c['shortfall_year']} short). Content is not dropped or compressed - review the allocation or the calendar.")
    return c


def place_v2(units_slice, weeks, half_term, lpw, teach_in_half_term=False, fill_surplus=True):
    """Rows for one term: teaching weeks carry LSN 1..lpw; the half-term week is a clearly marked break row (or teaching if chosen);
    spare slots after the last unit become revision / assessment rows - official lesson counts are never changed."""
    tw = teaching_weeks(weeks, half_term, teach_in_half_term)
    rows, ui = [], 0
    for w in range(1, int(weeks) + 1):
        if w not in tw:
            rows.append({"break": True, "wk": w}); continue
        for li in range(lpw):
            if ui < len(units_slice):
                ctx, u = units_slice[ui]; ui += 1
                rows.append({"wk": w, "lsn": li + 1, "ctx": ctx, "unit": u, "first_of_week": li == 0})
            elif fill_surplus:
                rows.append({"filler": True, "wk": w, "lsn": li + 1, "first_of_week": li == 0})
    if ui < len(units_slice): raise ValueError("internal: units exceed the term capacity")
    return rows
