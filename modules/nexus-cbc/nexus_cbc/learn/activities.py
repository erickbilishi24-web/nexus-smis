"""Learner-centred practical activities for the lesson-development steps, set in Kenyan everyday contexts.

The activity is built from the unit's own focus (taken from the design's specific learning outcome). Numeric place-value units
get worked examples whose answers are computed here, so they are always correct. Every other unit gets an activity in a local
setting chosen from its learning-area family. Examples are suggestions for the teacher, not official curriculum text.
Official competency / value / PCI / link sentences are woven into the steps (not listed separately)."""
import re, zlib

PLACES = ["ones", "tens", "hundreds", "thousands", "ten thousands", "hundred thousands", "millions", "ten millions"]
# (number, Kenyan context phrase with {n}, position of the digit to ask about counted from the right, 0 = ones)
POOL = {
    5: [(73280, "{n} kg of maize harvested by a farmers' group", 3), (58140, "the Ksh {n} paid for a dairy cow at the market", 4), (92465, "{n} litres of water used at a school in a term", 1)],
    6: [(254800, "the Ksh {n} collected as school fees in one term", 4), (618350, "{n} litres of milk collected by a dairy cooperative in a month", 3), (305972, "the Ksh {n} earned from selling tea leaves", 5)],
    7: [(3465200, "the Ksh {n} raised to build a new classroom block", 2), (1209640, "{n} passengers who used a bus park in one year", 5), (2058370, "{n} bags of coffee delivered to a cooperative", 4)],
}
WARMUP = (46500, "the Ksh {n} raised at a school harambee", 2)


def _fmt(n): return f"{n:,}"


def _pv(n, pos):
    d = int(str(n)[-1 - pos]); return d, PLACES[pos], d * 10 ** pos


def _pick(unit_title, k):
    return zlib.crc32((unit_title + str(k)).encode()) % 3


def _size(text):
    t = text.lower()
    if "million" in t: return 7
    if re.search(r"hundred thousand|100\s?000|100,000|6[- ]digit", t): return 6
    if re.search(r"ten thousand|10\s?000|10,000|5[- ]digit|thousand", t): return 5
    return 5


def _short(note, n=0):
    """name of an official note: 'Communication and collaboration: Speaking...' -> name and the 'as learners...' clause."""
    if not note: return "", ""
    name = re.split(r"[:–-]\s|\s+(?=(?:as|when|while) learners)", note, 1)[0].strip().rstrip(".")
    m = re.search(r"\b(as learners [^.]*|when learners [^.]*|while learners [^.]*)", note, re.I)
    return name, (m.group(1).strip().rstrip(".") if m else "")


def numeric_place_value(unit_title, focus, res, prev=None):
    size = _size(focus + " " + unit_title)
    pool = POOL[size]; k = _pick(unit_title, 1)
    b, c = pool[k], pool[(k + 1) % 3]
    app = res[0].lower() if res else "place value apparatus"
    totalv = "total value" in unit_title.lower() and "place value" not in unit_title.lower()
    n1, cx1, p1 = WARMUP; d1, pl1, tv1 = _pv(n1, p1)
    n2, cx2, p2 = b; n3, cx3, p3 = c; d3, pl3, tv3 = _pv(n3, p3)
    ph = lambda cx, n: cx.format(n=_fmt(n))
    a1 = (f"Ask a learner to work out the total value of the digit {d1} in {ph(cx1, n1)}: the {d1} is in the {pl1} place, so its total value is {_fmt(tv1)}."
          if totalv else
          f"Ask a learner to identify the place value of the digit {d1} in {ph(cx1, n1)} on the place value chart: it is in the {pl1} place, so its total value is {_fmt(tv1)}.")
    return {
        "a1": a1,
        "a2": f"In groups, learners use {app} to build a number from real life, {ph(cx2, n2)}; each member names the place value and total value of one digit and the group checks.",
        "a3": f"Each learner writes a real-life number, {ph(cx3, n3)}, in a place value table and gives the place value and total value of every digit (e.g. the {d3} is in the {pl3} place, so its total value is {_fmt(tv3)}).",
        "a4": "a learner from each group reads their number aloud, writes it in words and shows the place value and total value of one digit.",
    }


FAMILY_CTX = {
    "numeric": "a market stall, shop receipts or farm produce",
    "language": "a conversation at the market, a school assembly announcement or a village meeting",
    "arts": "locally available materials such as clay, sisal, banana fibre or recycled containers",
    "physical": "the school field, using local materials such as balls made from recycled paper",
    "inquiry": "the school garden, the shamba, or water and plants found around the school compound",
    "values": "a school or community situation such as a harambee, a clean-up day or helping a neighbour",
    "general": "a local market, the school compound or the learners' home area",
}


def generic(fam, unit_title, focus, ctxhint=""):
    cx = FAMILY_CTX.get(fam, FAMILY_CTX["general"])
    hint = (" " + ctxhint) if ctxhint else ""
    return {
        "a1": f"Ask a learner to demonstrate {focus} using an example from {cx}, while the class watches and says what they notice.",
        "a2": f"In groups, learners choose an example from {cx} and apply {focus}; each member takes a turn and the group checks the result." + hint,
        "a3": f"Each learner makes their own example from {cx} and applies {focus} to it, then records the result.",
        "a4": f"a learner from each group presents their example from {cx} and explains how they applied {focus}.",
    }


def activities(ctx, unit_title, focus, fam, res, ctxhint=""):
    text = f"{focus} {unit_title}".lower()
    if fam == "numeric" and re.search(r"place value|total value|digits?\b", text):
        return numeric_place_value(unit_title, focus, res)
    return generic(fam, unit_title, focus, ctxhint)


def infuse(steps, acts, comp, val, pci, link):
    """steps: s1..s4 (lists of lines). Replaces ONE line per step with the learner activity and weaves in the official
    competency / value / PCI / link, so line counts (lesson length) stay the same."""
    s1, s2, s3, s4 = [list(s) for s in steps]
    cn, cw = _short(comp[0] if comp else "")
    vn, vw = _short(val[0] if val else "")
    pn, pw = _short(pci[0] if pci else "")
    ln = (link[0] if link else "").strip().rstrip(".")
    s1[-1] = acts["a1"] + " Invite two or three responses."
    act2 = f"Learner activity: {acts['a2']}" + (f" Core competency – {cn}" + (f": {cw}." if cw else ".") if cn else "")
    if s2[-1].startswith("Expected learner actions"): s2[-1] = act2           # default steps: replace the generic closing line
    else: s2[-1] = s2[-1].rstrip() + " " + act2                                # other families: keep their line, add the activity to it
    s3[1] = f"{acts['a3']}" + (f" Value – {vn}" + (f": {vw}." if vw else ".") if vn else "")
    s4[1] = "Learners explain their reasoning and justify their responses to the class" + (f", linking to {ln}." if ln else ".")
    s4[3] = f"Selected learners present: {acts['a4']}" + (f" PCI – {pn}" + (f": {pw}." if pw else ".") if pn else "")
    return s1, s2, s3, s4
