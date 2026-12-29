"""Lessons-per-week allocation. Never assumed: an unknown allocation is reported as missing so the school can supply it.

Priority (as specified): 1) the school's approved timetable, 2) authorised grade + learning-area configuration ('*' scope),
3) administrator-approved manual adjustment (school scope).
"""
from . import db

ORDER = ("timetable", "config", "admin")


class AllocationMissing(ValueError):
    pass


def _norm(area): return (area or "").strip().lower()


def set_allocation(con, scope, grade, area, lpw, source, who):
    if source not in ORDER: raise ValueError("source must be timetable, config or admin")
    lpw = int(lpw)
    if not 1 <= lpw <= 15: raise ValueError("lessons per week must be 1-15")
    if source == "config" and scope != "*": raise ValueError("configuration allocations are global (scope '*')")
    if source != "config" and scope == "*": raise ValueError("timetable/admin allocations belong to one school")
    con.execute("INSERT INTO lesson_allocation(scope,grade,learning_area,lessons_per_week,source,set_by,updated_at) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(scope,grade,learning_area,source) DO UPDATE SET lessons_per_week=excluded.lessons_per_week,set_by=excluded.set_by,updated_at=excluded.updated_at",
                (scope, str(grade), _norm(area), lpw, source, who, db.now()))
    con.commit(); return lpw


def resolve(con, school_id, grade, area):
    """-> {"lessons_per_week": n, "source": ...}; raises AllocationMissing when no source knows it."""
    for src in ORDER:
        scope = "*" if src == "config" else school_id
        r = con.execute("SELECT lessons_per_week FROM lesson_allocation WHERE scope=? AND grade=? AND learning_area=? AND source=?", (scope, str(grade), _norm(area), src)).fetchone()
        if r: return {"lessons_per_week": r["lessons_per_week"], "source": src}
    raise AllocationMissing(f"The weekly lesson allocation for Grade {grade} {area} is not configured. Ask the administrator to enter it from the school timetable.")


def listing(con, school_id):
    return [dict(r) for r in con.execute("SELECT scope,grade,learning_area,lessons_per_week,source,set_by,updated_at FROM lesson_allocation WHERE scope IN (?, '*') ORDER BY CAST(grade AS INTEGER),grade,learning_area,source", (school_id,))]


def set_calendar(con, school_id, year, term, weeks, half_term, who):
    weeks = int(weeks)
    if not 1 <= weeks <= 20: raise ValueError("weeks in the term must be 1-20")
    if half_term not in (None, "", 0):
        half_term = int(half_term)
        if not 1 <= half_term <= weeks: raise ValueError("half-term week must be one of the term's weeks")
    else: half_term = None
    con.execute("INSERT INTO term_calendar(school_id,year,term,weeks,half_term_week,set_by,updated_at) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(school_id,year,term) DO UPDATE SET weeks=excluded.weeks,half_term_week=excluded.half_term_week,set_by=excluded.set_by,updated_at=excluded.updated_at",
                (school_id, int(year), int(term), weeks, half_term, who, db.now()))
    con.commit()


def calendar(con, school_id, year):
    return {r["term"]: dict(r) for r in con.execute("SELECT term,weeks,half_term_week FROM term_calendar WHERE school_id=? AND year=?", (school_id, int(year)))}
