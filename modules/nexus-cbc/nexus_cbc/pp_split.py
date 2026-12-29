"""Pre-Primary designs (PP1, PP2) are issued as ONE document that holds all five learning activities. KICD's rationalised framework lists
them as five learning areas, so the parsed design is split by STRAND NAME into five documents (the teacher then picks Language,
Mathematical, Creative, Environmental or Religious Education Activities). Nothing is rewritten: strands and sub-strands are only distributed.
A strand whose name matches no rule (e.g. a stray 'Link to PCI' heading) stays with the activity of the strand before it."""
import copy, re

AREAS = ["Language Activities", "Mathematical Activities", "Creative Activities", "Environmental Activities", "Religious Education Activities"]
RULES = [   # order matters: 'LISTENING AND RESPONDING' is a music strand, plain LISTENING is language
    ("Creative Activities", r"picture making|modell|paper craft|creating shapes|construction|ornament|performance|listening\s+and\s+respon|musical|motor skills|fun games|swimming|movement|art\b|craft"),
    ("Language Activities", r"listening|speaking|reading|writing|language|pre-?reading|pre-?writing"),
    ("Mathematical Activities", r"classification|numbers?\b|measurement|mathematic|sorting|shapes"),
    ("Environmental Activities", r"social\s+environment|health\s+practices|natural\s+environment|environ.{0,4}\s*mental|care\s+and\s+safety|environment"),
    ("Religious Education Activities", r"qur|pillars|devotional|moral teaching|islamic|\bcreation\b|worship|manifestation|scripture|yoga|sadachar|christian|bible|hindu|religio"),
]


def area_of(strand_name):
    n = re.sub(r"\s+", " ", (strand_name or "")).strip().lower()
    if n.startswith("link") or "pertinent" in n or "●" in n: return None
    for area, rx in RULES:
        if re.search(rx, n): return area
    return None


def is_pre_primary(P):
    return str(P.meta.get("grade") or "").upper() in ("PP1", "PP2")


def split(P):
    """-> [(area, Parsed)] in the order of AREAS that have content. Returns [] when the design is not Pre-Primary or cannot be split."""
    if not is_pre_primary(P): return []
    owner, cur = {}, None
    for no, name in P.strands.items():
        a = area_of(name)
        if a: cur = a
        owner[no] = a or cur
    if not any(owner.values()): return []
    out = []
    for area in AREAS:
        nos = {no for no, a in owner.items() if a == area}
        subs = [s for s in P.subs if s["strand_no"] in nos]
        if not subs: continue
        Q = copy.copy(P); Q.meta = dict(P.meta); Q.meta["learning_area"] = area
        Q.strands = {no: n for no, n in P.strands.items() if no in nos}
        Q.subs = subs; codes = {s["code"] for s in subs}
        Q.rubrics = [r for r in P.rubrics if r.get("after") in codes]
        Q.flags = [f for f in P.flags if f[4] in codes or (f[4] is None and not out)]
        out.append((area, Q))
    return out
