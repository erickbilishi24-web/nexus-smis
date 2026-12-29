"""Official term dates, kept up to date.

Source of truth, in order: (1) the school's own calendar for the year (an administrator's decision); (2) the Ministry of Education
circular for that year, stored with its dates, source and when it was fetched; (3) a PROJECTION from the latest official year
(clearly marked, never presented as official); (4) the built-in seed (the 2026 circular). The engine refreshes the official
calendar by itself (when the year has none stored, or the last check is over a week old) and an administrator can paste a new
circular or press 'Check for updated term dates'. Weeks and the half-term week are DERIVED from the dates, never typed in twice."""
import re, json, math, datetime as dt, urllib.request, os
from . import db

SOURCES = [s for s in os.environ.get("NEXUS_CALENDAR_SOURCES", "https://www.education.go.ke/").split(",") if s.strip()]   # pages that publish the circular
CHECK_EVERY_DAYS = 7

SEED = {  # Ministry of Education circular dated 9 Oct 2025: basic education term dates, 2026
    2026: {1: ("2026-01-05", "2026-04-02", "2026-02-25", "2026-03-01"),
           2: ("2026-04-27", "2026-07-31", "2026-06-24", "2026-06-28"),
           3: ("2026-08-24", "2026-10-23", None, None)}}
SEED_SOURCE = "Ministry of Education circular of 9 October 2025 (2026 academic calendar)"

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], 1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
DATE = r"(?:(?:mon|tues?|wed(?:nes)?|thur?s?|fri|sat(?:ur)?|sun)(?:day)?,?\s+)?(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+)?([A-Za-z]{3,9})\.?,?\s*(\d{4})|([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})"


def _d(m):
    if m.group(1): day, mon, yr = int(m.group(1)), m.group(2), int(m.group(3))
    else: mon, day, yr = m.group(4), int(m.group(5)), int(m.group(6))
    mo = MONTHS.get(mon.lower()[:9]) or MONTHS.get(mon.lower()[:3])
    return dt.date(yr, mo, day) if mo else None


def _dates(text): return [d for d in (_d(m) for m in re.finditer(DATE, text, re.I)) if d]


def weeks_between(opens, closes): return max(1, math.ceil(((closes - opens).days + 1) / 7))


def half_term_week(opens, hs):
    if not hs: return None
    return (hs - opens).days // 7 + 1


def parse(text, year=None):
    """Read term rows ('Term I  6th January 2026  2nd April 2026  13 weeks') and half-term rows from the text of a circular or a page.
    -> {year: {term: dict(opens, closes, weeks, half_start, half_end)}} for the basic-education table."""
    text = re.sub(r"[\u00a0\|\u00b7\t]+", " ", text.replace("^", ""))
    out, terms, halves = {}, [], []
    for line in re.split(r"\n|(?=\bTerm\s+(?:I{1,3}|[123])\b)|(?=\bHalf[- ]?term\b)", text, flags=re.I):
        ds = _dates(line)
        if len(ds) < 2: continue
        m = re.match(r"\s*(?:\d{4}\s+)?Term\s+(I{1,3}|[123])\b", line, re.I)
        if m:
            t = {"I": 1, "II": 2, "III": 3}.get(m.group(1).upper()) or int(m.group(1))
            terms.append((t, ds[0], ds[1]))
        elif re.match(r"\s*(?:mid[- ]?term|half[- ]?term)", line, re.I): halves.append((ds[0], ds[1]))
    for t, o, c in terms:
        if year and o.year != int(year): continue
        y = out.setdefault(o.year, {})
        if t in y: continue                          # first table wins (basic education precedes the teacher-training table)
        hs = next(((a, b) for a, b in halves if o <= a <= c), None)
        y[t] = {"opens": o.isoformat(), "closes": c.isoformat(), "weeks": weeks_between(o, c), "half_start": hs[0].isoformat() if hs else None, "half_end": hs[1].isoformat() if hs else None}
    return {y: v for y, v in out.items() if len(v) == 3}


def store(con, year, terms, source, origin):
    for t, r in terms.items():
        con.execute("INSERT INTO official_term_calendar(year,term,opens,closes,weeks,half_start,half_end,source,origin,fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(year,term) DO UPDATE SET opens=excluded.opens,closes=excluded.closes,weeks=excluded.weeks,half_start=excluded.half_start,half_end=excluded.half_end,source=excluded.source,origin=excluded.origin,fetched_at=excluded.fetched_at",
                    (int(year), int(t), r["opens"], r["closes"], r["weeks"], r.get("half_start"), r.get("half_end"), source, origin, db.now()))
    con.commit()


def seed(con):
    for y, terms in SEED.items():
        if con.execute("SELECT 1 FROM official_term_calendar WHERE year=? LIMIT 1", (y,)).fetchone(): continue
        T = {}
        for t, (o, c, hs, he) in terms.items():
            od, cd = dt.date.fromisoformat(o), dt.date.fromisoformat(c)
            T[t] = {"opens": o, "closes": c, "weeks": weeks_between(od, cd), "half_start": hs, "half_end": he}
        store(con, y, T, SEED_SOURCE, "seed")


def last_check(con):
    r = con.execute("SELECT MAX(checked_at) c FROM calendar_check").fetchone()
    return r["c"] if r else None


def sync(con, texts=None, urls=None, fetch=None, timeout=6):
    """Look for the newest circular. `texts` ({name: text}) lets an administrator paste one; otherwise each source page is fetched.
    Returns a report: which years were found/updated, from where, and what failed. Never raises - an offline server keeps what it has."""
    rep = {"found": [], "errors": [], "checked_at": db.now()}
    items = list((texts or {}).items())
    if not texts:
        for u in (urls or SOURCES):
            try:
                body = (fetch or (lambda x: urllib.request.urlopen(urllib.request.Request(x, headers={"User-Agent": "NEXUS-CBC/0.5"}), timeout=timeout).read().decode("utf-8", "ignore")))(u)
                items.append((u, re.sub(r"<[^>]+>", "\n", body)))
            except Exception as e: rep["errors"].append(f"{u}: {str(e)[:100]}")
    for name, text in items:
        for y, terms in parse(text).items():
            cur = con.execute("SELECT origin FROM official_term_calendar WHERE year=? LIMIT 1", (y,)).fetchone()
            if cur and cur["origin"] == "manual" and not texts: continue          # an administrator's entry is not overwritten by a web fetch
            store(con, y, terms, name if name.startswith("http") else "Pasted circular", "manual" if texts else "web")
            rep["found"].append({"year": y, "source": name, "weeks": [terms[t]["weeks"] for t in (1, 2, 3)]})
    con.execute("INSERT INTO calendar_check(checked_at,found,errors) VALUES(?,?,?)", (rep["checked_at"], json.dumps(rep["found"]), json.dumps(rep["errors"]))); con.commit()
    return rep


def ensure_fresh(con, year, fetch=None):
    """Called whenever a calendar is needed: refresh when the year has no official calendar or the last check is stale."""
    seed(con)
    have = con.execute("SELECT 1 FROM official_term_calendar WHERE year=? AND origin!='projection' LIMIT 1", (int(year),)).fetchone()
    lc = last_check(con)
    stale = True
    if lc:
        try: stale = (dt.datetime.utcnow() - dt.datetime.fromisoformat(lc.replace("Z", ""))).days >= CHECK_EVERY_DAYS
        except Exception: stale = True
    if (not have or stale) and os.environ.get("NEXUS_CALENDAR_AUTOSYNC", "1") != "0":
        try: sync(con, fetch=fetch)
        except Exception: pass


def official(con, year):
    seed(con); year = int(year)
    rows = {r["term"]: dict(r) for r in con.execute("SELECT * FROM official_term_calendar WHERE year=?", (year,))}
    if len(rows) == 3: return rows, "official"
    prev = [r["year"] for r in con.execute("SELECT DISTINCT year FROM official_term_calendar WHERE year<? ORDER BY year DESC", (year,))]
    if not prev: return {}, "none"
    base = {r["term"]: dict(r) for r in con.execute("SELECT * FROM official_term_calendar WHERE year=?", (prev[0],))}
    out = {}
    for t, r in base.items():                                # same shape, 52 weeks per year later, so the weekdays line up
        delta = dt.timedelta(days=(year - prev[0]) * 364); sh = lambda x: (dt.date.fromisoformat(x) + delta).isoformat() if x else None
        out[t] = dict(r, year=year, opens=sh(r["opens"]), closes=sh(r["closes"]), half_start=sh(r["half_start"]), half_end=sh(r["half_end"]), origin="projection",
                      source=f"Projected from the {prev[0]} Ministry calendar - the {year} circular has not been found yet")
    return out, "projection"


def effective(con, school_id, year, refresh=True):
    """{term: {weeks, half_term_week, opens, closes, origin, source}} - the school's own entry, else the official/projected calendar."""
    if refresh: ensure_fresh(con, year)
    off, kind = official(con, year)
    mine = {r["term"]: dict(r) for r in con.execute("SELECT term,weeks,half_term_week FROM term_calendar WHERE school_id=? AND year=?", (school_id, int(year)))}
    out = {}
    for t in (1, 2, 3):
        o = off.get(t)
        if o:
            od = dt.date.fromisoformat(o["opens"]); hs = dt.date.fromisoformat(o["half_start"]) if o.get("half_start") else None
            e = {"weeks": o["weeks"], "half_term_week": half_term_week(od, hs) if hs else None, "opens": o["opens"], "closes": o["closes"], "origin": o["origin"] if kind == "official" else "projection", "source": o["source"]}
        else:
            e = {"weeks": 13, "half_term_week": None, "opens": None, "closes": None, "origin": "default", "source": "No official calendar stored; 13 weeks assumed"}
        if t in mine: e.update(weeks=mine[t]["weeks"], half_term_week=mine[t]["half_term_week"], origin="school", source="Set by your school administrator")
        out[t] = e
    return out
