"""Teachable-unit generation, validation and storage.

Providers (same interface):
  LLMProvider       - production path: structured JSON from an LLM, validated, retried, never trusted blindly
  ReviewedFileProvider - import units that a curriculum specialist reviewed (JSON)
  HeuristicProvider - deterministic offline fallback; output is flagged low-confidence and needs review/regeneration
Every provider output passes validate_units(); only valid sets can be stored. Official text is never altered:
units reference official SLO / experience / KIQ rows by id and carry their own AI-derived wording separately.
"""
import json, math, os, re, urllib.request
from . import db, config

STOP = set("how why what can are not but all any our one two the has have was were who may also each other more than then them they you your she him her his its it's too out off per via about over under between while after before when where which will would should could group groups ".split() + "the of and in to a an by for on at with using use from as is are be that this their its into or real life different situations situation learning day daily activities learners learner out work".split())
RESOURCE_LEXICON = ["number cards", "number charts", "charts", "cards", "place value apparatus", "place value charts", "cut outs", "worksheets", "work sheets",
                    "calculators", "IT devices", "digital devices", "videos", "models", "containers", "thermometers", "rulers", "tape measure",
                    "protractors", "pair of compasses", "beam balance", "clocks", "stop watches", "graph paper", "grids", "locally available materials",
                    "counters", "fraction cards", "flip cards", "inequality cards", "price list", "bills", "cheques", "puzzles"]


def stems(t):
    return {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", t.lower()) if w not in STOP}


def lower1(s):
    return s[:1].lower() + s[1:] if s else s


def cap(s):
    s = s.strip()
    return s[:1].upper() + s[1:] if s else s


def strip_tail(s):
    s = re.sub(r"\s+(in|for)\s+(different|learning|real[- ]life|real life)\s+(life\s+)?(situations?|contexts?)\.?$", "", s.strip(), flags=re.I)
    return s.strip(" .")


IRREG = {"test": "testing", "express": "expressing", "work": "working", "apply": "applying", "form": "forming", "solve": "solving", "use": "using",
         "identify": "identifying", "read": "reading", "write": "writing", "round": "rounding", "classify": "classifying", "create": "creating",
         "draw": "drawing", "make": "making", "determine": "determining", "convert": "converting", "compare": "comparing", "add": "adding",
         "multiply": "multiplying", "divide": "dividing", "subtract": "subtracting", "illustrate": "illustrating", "calculate": "calculating",
         "construct": "constructing", "bisect": "bisecting", "measure": "measuring", "relate": "relating", "describe": "describing",
         "perform": "performing", "interpret": "interpreting", "prepare": "preparing", "collect": "collecting", "state": "stating", "recognise": "recognising",
         "recognize": "recognising", "generate": "generating", "play": "playing", "discuss": "discussing", "sort": "sorting", "plot": "plotting"}


def gerund(verb):
    v = verb.lower()
    if v in IRREG: return IRREG[v]
    if v.endswith("ie"): return v[:-2] + "ying"
    if v.endswith("e") and not v.endswith("ee"): return v[:-1] + "ing"
    return v + "ing"


def to_gerund_phrase(text):
    m = re.match(r"^\s*([A-Za-z]+)\b(.*)$", re.sub(r"\s+", " ", text.strip()), re.S)
    if not m: return text
    verb, rest = m.groups()
    if verb.lower() == "work" and rest.startswith(" out"):
        return "Working out" + rest[4:]
    m2 = re.match(r"^ and ([a-z]+)\b(.*)$", rest, re.S)
    if m2 and m2.group(1) in PAIRED_VERBS:                                   # "Read and write numbers" -> "Reading and writing numbers"
        rest = " and " + gerund(m2.group(1)) + m2.group(2)
    return cap(gerund(verb)) + rest


PAIRED_VERBS = {"read", "write", "add", "subtract", "multiply", "divide", "identify", "use", "draw", "measure", "calculate", "solve", "compare", "order",
                "round", "estimate", "classify", "construct", "convert", "represent", "state", "explain", "describe", "apply", "create", "name", "record",
                "interpret", "list", "sort", "make", "find", "work", "express", "determine", "test", "simplify", "factorise", "factorize"}


def enumeration(text):
    """Find a list of >=4 numbers like '2, 3, 4, 5, 6, 8, 9,10 and 11' -> (start, end, [items])."""
    m = re.search(r"(\d+(?:\s*,\s*\d+){3,}(?:\s*(?:,|and)\s*\d+)?)", text)
    if not m: return None
    items = re.findall(r"\d+", m.group(1))
    return (m.start(1), m.end(1), items) if len(items) >= 4 else None


def fmt_list(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ------------------------------------------------------------------ heuristic provider
class HeuristicProvider:
    name = "heuristic-v1"
    confidence = 0.35

    def generate(self, ctx):
        N = ctx["lessons"]
        slos = ctx["slos"]
        C = [s for s in slos if s["kind"] != "attitudinal"] or slos[:1]
        A = [s for s in slos if s["kind"] == "attitudinal"]
        exps = ctx["exps"]
        emap = self.map_experiences(slos, exps)
        reserve = 1 if (N >= 3 and (A or len(C) > 1)) or N >= 4 else 0
        L = N - reserve
        groups = self.allocate(C, emap, L)           # list of (slo_list, part_index, parts)
        units = []
        for gi, (g, pi, pn, enum_chunk) in enumerate(groups):
            units.append(self.make_unit(ctx, g, pi, pn, enum_chunk, emap))
        if reserve:
            units.append(self.final_unit(ctx, A, C, emap))
        # sequence, KIQ distribution, experience coverage safety net
        q = len(ctx["kiqs"])
        for i, u in enumerate(units, 1):
            u["seq"] = i
            u["kiq_idx"] = [ctx["kiqs"][min(q - 1, (i * q - 1) // N)]["idx"]] if q else []
        covered = {e for u in units for e in u["exp_idx"]}
        for e in exps:
            if e["idx"] not in covered:
                tgt = units[min(len(units) - 1, (e["idx"] - 1) * len(units) // max(1, len(exps)))]
                tgt["exp_idx"].append(e["idx"]); tgt["exp_basis"] = "ai_mapped"
        return units

    def map_experiences(self, slos, exps):
        m = {}
        k = len(slos)
        for e in exps:
            es = stems(e["text"])
            best, sc = None, 0
            for i, s in enumerate(slos):
                o = len(es & stems(s["text"])) / (1 + 0.15 * len(stems(s["text"])))
                if o > sc: best, sc = i, o
            if best is None or sc < 0.5:
                best = min(k - 1, int((e["idx"] - 1) * k / max(1, len(exps))))
            m.setdefault(slos[best]["letter"], []).append(e["idx"])
        return m

    def weight(self, s, emap):
        en = enumeration(s["text"])
        return 1 + 0.6 * len(emap.get(s["letter"], [])) + (0.3 * (len(en[2]) - 3) if en else 0) + 0.002 * len(s["text"])

    def allocate(self, C, emap, L):
        w = [self.weight(s, emap) for s in C]
        out = []
        if len(C) >= L:      # merge adjacent outcomes into L groups (balanced by weight)
            target = sum(w) / L
            groups, cur, acc = [], [], 0
            for i, s in enumerate(C):
                cur.append(s); acc += w[i]
                remaining_slos, remaining_groups = len(C) - i - 1, L - len(groups) - 1
                if (acc >= target * 0.9 and remaining_groups > 0 and remaining_slos >= remaining_groups) or remaining_slos == remaining_groups and remaining_groups > 0:
                    groups.append(cur); cur, acc = [], 0
            if cur: groups.append(cur)
            while len(groups) > L: groups[-2].extend(groups.pop())
            while len(groups) < L:
                big = max(range(len(groups)), key=lambda i: len(groups[i])); g = groups[big]
                groups[big:big + 1] = [g[:1], g[1:]] if len(g) > 1 else [g]
                if len(groups) < L and all(len(x) == 1 for x in groups): break
            return [(g, 1, 1, None) for g in groups]
        # more lessons than outcomes: split heavier outcomes
        share = [1] * len(C)
        extra = L - len(C)
        tot = sum(w)
        quota = [wi / tot * L for wi in w]
        share = [max(1, int(q)) for q in quota]
        while sum(share) < L:
            i = max(range(len(C)), key=lambda i: quota[i] - share[i]); share[i] += 1
        while sum(share) > L:
            i = max((i for i in range(len(C)) if share[i] > 1), key=lambda i: share[i] - quota[i]); share[i] -= 1
        for s, n in zip(C, share):
            en = enumeration(s["text"])
            chunks = None
            if en and n > 1:
                items = en[2]; sz = math.ceil(len(items) / min(n, len(items)))
                chunks = [items[i:i + sz] for i in range(0, len(items), sz)]
            for p in range(n):
                out.append(([s], p + 1, n, (chunks[p] if chunks and p < len(chunks) else None)))
        return out

    def core(self, s, enum_chunk):
        t = strip_tail(s["text"])
        en = enumeration(t)
        if enum_chunk and en:
            t = t[:en[0]] + fmt_list(enum_chunk) + t[en[1]:]
        return t

    def make_unit(self, ctx, g, pi, pn, enum_chunk, emap):
        cores = [self.core(s, enum_chunk) for s in g]
        if len(cores) == 1:
            title = to_gerund_phrase(cores[0])
        elif len(cores) == 2:
            title = to_gerund_phrase(cores[0]) + " and " + to_gerund_phrase(cores[1]).lower()
        else:
            title = to_gerund_phrase(cores[0]) + ", " + ", ".join(to_gerund_phrase(c).lower() for c in cores[1:-1]) + " and " + to_gerund_phrase(cores[-1]).lower()
        stage = ""
        if pn > 1 and not enum_chunk:
            stage = {1: "introductory examples", pn: "application problems"}.get(pi, "guided practice")
            mid = ["Exploring", "Practising", "Extending", "Consolidating", "Demonstrating"]
            lab = "Introducing" if pi == 1 else "Applying" if pi == pn else (mid[(pi - 2) % len(mid)] + (f" ({(pi - 2) // len(mid) + 2})" if (pi - 2) >= len(mid) else ""))
            title = lab + ": " + title[:1].lower() + title[1:]
        exp_idx = sorted({e for s in g for e in emap.get(s["letter"], [])})
        if pn > 1 and exp_idx:
            exp_idx = [exp_idx[min(len(exp_idx) - 1, (pi - 1) * len(exp_idx) // pn)]] if len(exp_idx) >= pn else exp_idx
        main = g[0]
        skill = cap(cores[0])
        value = self.value_name(ctx)
        verb = cores[0].split()[0].lower()
        knowledge = f"State and explain the key ideas involved in {lower1(to_gerund_phrase(cores[0]))}"
        attitude = f"Work cooperatively with others, showing {value.lower()}, while {lower1(to_gerund_phrase(cores[0]))}"
        return {"seq": 0, "title": cap(title), "focus": cap(cores[0]), "slo_letters": [s["letter"] for s in g], "exp_idx": exp_idx or [],
                "exp_basis": "ai_mapped", "stage": stage, "enum": enum_chunk,
                "outcomes": {"knowledge": knowledge, "skill": skill, "attitude": attitude},
                "assessment_kind": self.assess_kind(cores[0])}

    def final_unit(self, ctx, A, C, emap):
        last = C[-1]
        apply_slos = [s for s in C if re.match(r"^\s*apply", s["text"], re.I)]
        att = A[0]["text"] if A else f"appreciate the use of {ctx['name'].lower()} in real life situations"
        covered = [s["letter"] for s in A]
        skill = strip_tail(apply_slos[-1]["text"]) if apply_slos else f"apply {ctx['name'].lower()} to solve problems in real life situations"
        return {"seq": 0, "title": cap(f"Applying {ctx['name'].lower()} in real-life situations, reflection and assessment"),
                "focus": cap(skill), "slo_letters": covered + ([apply_slos[-1]["letter"]] if apply_slos else []), "exp_idx": [], "exp_basis": "ai_mapped",
                "stage": "consolidation", "enum": None,
                "outcomes": {"knowledge": f"Recall the main ideas covered in {ctx['name'].lower()}", "skill": cap(skill),
                             "attitude": cap(strip_tail(att)) + " (from the official attitudinal outcome)"},
                "assessment_kind": "performance"}

    def value_name(self, ctx):
        v = ctx.get("values_") or []
        if not v: return "respect"
        return re.split(r"\s+as\s+learners|:|\.|;", v[0])[0].strip().rstrip(",") or "respect"

    def assess_kind(self, text):
        t = text.lower()
        if re.match(r"(draw|construct|make|create|bisect|measure|prepare|play|model)", t): return "practical"
        if re.match(r"(calculat|work out|solve|determine|find|convert|multiply|divide|add|subtract|simplify|form|express|round|test|apply|compare)", t): return "written"
        return "oral"


class ReviewedFileProvider:
    """Units reviewed by a curriculum specialist. File name '<grade>_<Learning_Area>.units.txt' (pipe format) in a folder.
    Line: title | SLO letters ('*' marks the consolidation unit) | experience numbers | skill outcome."""
    name = "reviewed-file"
    confidence = 0.9

    def __init__(self, folder):
        self.folder = folder

    def _load(self, ctx):
        fn = os.path.join(self.folder, f"{ctx['grade']}_{ctx['learning_area'].replace(' ', '_')}.units.txt")
        if not os.path.exists(fn): raise LookupError("no reviewed unit file " + fn)
        sections, cur = {}, None
        with open(fn, encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if line.startswith("## "): cur = line[3:].strip(); sections[cur] = []
                elif line.strip() and not line.startswith("#") and cur: sections[cur].append([x.strip() for x in line.split("|")])
        return sections

    def generate(self, ctx):
        rows = self._load(ctx).get(ctx["code"])
        if rows is None: raise LookupError("no reviewed units for " + ctx["code"])
        H = HeuristicProvider()
        value = H.value_name(ctx)
        att_slo = next((s for s in ctx["slos"] if s["kind"] == "attitudinal"), None)
        out = []
        for i, (title, letters, exps, skill) in enumerate(rows, 1):
            final = "*" in letters
            L = [x.strip("* ") for x in letters.split(",") if x.strip("* ")]
            E = [int(x) for x in exps.split(",") if x.strip()]
            kn = f"State and explain the key ideas in {title[:1].lower() + title[1:]}"
            if final:
                at = cap(strip_tail(att_slo["text"])) if att_slo else f"Appreciate the use of {ctx['name'].lower()} in real life"
                kn = f"Recall the main ideas covered in {ctx['name'].lower()}"
            else:
                at = f"Work cooperatively with others, showing {value.lower()}, while {lower1(to_gerund_phrase(skill))}"
            out.append({"seq": i, "title": title, "focus": skill, "slo_letters": L, "exp_idx": E, "exp_basis": "ai_mapped",
                        "stage": "consolidation" if final else "", "enum": None,
                        "outcomes": {"knowledge": kn, "skill": cap(skill), "attitude": at},
                        "assessment_kind": H.assess_kind(skill) if not final else "performance"})
        q = len(ctx["kiqs"]); n = len(out)
        for u in out: u["kiq_idx"] = [ctx["kiqs"][min(q - 1, (u["seq"] * q - 1) // n)]["idx"]] if q else []
        return out


class LLMProvider:
    """Production path. Needs ANTHROPIC_API_KEY. `transport` can be injected for tests."""
    name = "llm"
    confidence = 0.75

    SYSTEM = ("You are a Kenyan CBC curriculum specialist. You break ONE KICD sub-strand into teachable units. "
              "Use ONLY the supplied official outcomes, experiences and questions; never invent curriculum content. "
              "Return JSON only.")

    def __init__(self, transport=None, retries=3):
        self.transport = transport or self._http
        self.retries = retries
        self.name = "llm:" + config.LLM_MODEL

    def _http(self, system, user):
        key = os.environ.get(config.LLM_API_KEY_ENV)
        if not key: raise RuntimeError("ANTHROPIC_API_KEY not set")
        body = json.dumps({"model": config.LLM_MODEL, "max_tokens": 8000, "system": system, "messages": [{"role": "user", "content": user}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", body, {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)["content"][0]["text"]

    def prompt(self, ctx, feedback=""):
        o = "\n".join(f"{s['letter']}) [{s['kind']}] {s['text']}" for s in ctx["slos"])
        e = "\n".join(f"{x['idx']}. {x['text']}" for x in ctx["exps"])
        q = "\n".join(f"{x['idx']}. {x['text']}" for x in ctx["kiqs"])
        return f"""Grade {ctx['grade']} {ctx['learning_area']} - Strand {ctx['strand_name']} - Sub-strand {ctx['name']}
OFFICIAL SUGGESTED LESSONS: {ctx['lessons']}  -> you MUST return EXACTLY {ctx['lessons']} units.
OUTCOMES:\n{o}\nEXPERIENCES:\n{e}\nINQUIRY QUESTIONS:\n{q}
Rules: order from foundational understanding to application and assessment; cover every cognitive outcome and every experience; do not repeat content;
each title must say exactly what is taught (no 'Lesson 1'); merge or split outcomes by conceptual difficulty, not equal portions;
use pedagogy suited to the learning area. Also write for each unit three lesson outcomes (knowledge, skill, attitude) in observable language.
JSON: [{{"seq":1,"title":"","focus":"","slo_letters":["a"],"exp_idx":[1],"kiq_idx":[1],"outcomes":{{"knowledge":"","skill":"","attitude":""}},"assessment_kind":"oral|written|practical|performance"}}]
{feedback}"""

    def generate(self, ctx):
        fb = ""
        for _ in range(self.retries):
            txt = self.transport(self.SYSTEM, self.prompt(ctx, fb))
            m = re.search(r"\[.*\]", txt, re.S)
            try:
                data = json.loads(m.group(0))
            except Exception as ex:
                fb = f"Your previous reply was not valid JSON ({ex}). Return only the JSON array."; continue
            for u in data:
                u.setdefault("exp_basis", "ai_mapped"); u.setdefault("stage", ""); u.setdefault("enum", None)
            probs = validate_units(ctx, data)
            if not probs: return data
            fb = "Your previous answer was rejected: " + "; ".join(probs[:6]) + ". Fix and return the full JSON array again."
        raise ValueError("LLM output failed validation after retries: " + fb)


# ------------------------------------------------------------------ validation / coverage
def validate_units(ctx, units):
    p = []
    N = ctx["lessons"]
    if N is None: return ["official lesson count missing"]
    if len(units) != N: p.append(f"unit count {len(units)} != official {N}")
    seqs = [u.get("seq") for u in units]
    if seqs != list(range(1, len(units) + 1)): p.append("sequence numbers must run 1..N in order")
    letters = {s["letter"] for s in ctx["slos"]}
    cog = {s["letter"] for s in ctx["slos"] if s["kind"] != "attitudinal"}
    exps = {e["idx"] for e in ctx["exps"]}
    kiqs = {k["idx"] for k in ctx["kiqs"]}
    cl = {l for u in units for l in u.get("slo_letters", [])}
    ce = {i for u in units for i in u.get("exp_idx", [])}
    if cog - cl: p.append(f"uncovered cognitive outcomes: {sorted(cog - cl)}")
    if letters - cl and N >= len(letters): p.append(f"uncovered outcomes: {sorted(letters - cl)}")
    if exps - ce: p.append(f"uncovered experiences: {sorted(exps - ce)}")
    titles = [u.get("title", "").strip().lower() for u in units]
    if any(len(t) < 8 for t in titles): p.append("a title is empty or too short")
    if len(set(titles)) != len(titles): p.append("duplicate unit titles")
    if any(re.match(r"^lesson\s*\d+$", t) for t in titles): p.append("artificial 'Lesson n' title")
    for u in units:
        if not set(u.get("slo_letters", [])) <= letters: p.append(f"unit {u.get('seq')} cites unknown outcome")
        if not set(u.get("exp_idx", [])) <= exps: p.append(f"unit {u.get('seq')} cites unknown experience")
        if u.get("kiq_idx") and not set(u["kiq_idx"]) <= kiqs: p.append(f"unit {u.get('seq')} cites unknown inquiry question")
        o = u.get("outcomes") or {}
        if not all(o.get(k, "").strip() for k in ("knowledge", "skill", "attitude")): p.append(f"unit {u.get('seq')} lacks three outcomes")
        if re.search(r"by the end of the (sub[ -]?strand|lesson)|the learner is guided", " ".join(o.values()), re.I): p.append(f"unit {u.get('seq')} outcome contains boilerplate")
    return p


def coverage(ctx, units):
    cog = [s["letter"] for s in ctx["slos"]]
    cl = {l for u in units for l in u["slo_letters"]}
    ce = {i for u in units for i in u["exp_idx"]}
    return {"official_lessons": ctx["lessons"], "generated_units": len(units), "allocated_lessons": len(units),
            "slo_total": len(cog), "slo_covered": len(cl & set(cog)), "slo_missing": sorted(set(cog) - cl),
            "experience_total": len(ctx["exps"]), "experience_covered": len(ce & {e["idx"] for e in ctx["exps"]}),
            "experience_missing": sorted({e["idx"] for e in ctx["exps"]} - ce),
            "validation": "PASS" if not validate_units(ctx, units) else "FAIL",
            "problems": validate_units(ctx, units)}


# ------------------------------------------------------------------ storage
def _tokens(t): return {w for w in re.findall(r"[a-z]{4,}", (t or "").lower())}


def resources_for(ctx, unit):
    """Learning resources for ONE teachable unit, always from the design: (1) the sub-strand's row of the appendix of suggested resources;
    (2) otherwise the design's area-wide list, choosing the items that fit this unit's learning experiences; (3) otherwise resources the
    learning experiences themselves name ('using ...'); (4) as a last resort the learner's textbook and exercise books."""
    out = []
    from .learn import appendix as _ap
    for r in re.split(r",|\n|;|[\u2022\u25cf\uf0b7]", _ap.clean(ctx.get("resources") or "")):
        r = r.strip(" .")
        if r: out.append(cap(r))
    text = " ".join(e["text"] for e in ctx["exps"] if e["idx"] in unit["exp_idx"]).lower()
    for r in RESOURCE_LEXICON:
        if r.lower() in text and not any(r.lower() in o.lower() for o in out):
            out.append(cap(r))
    if not out:
        area = db.unj(ctx.get("area_resources")) or []
        want = _tokens(text + " " + (unit.get("title") or "") + " " + ctx.get("name", ""))
        scored = sorted(((len(_tokens(a) & want), i, a) for i, a in enumerate(area)), key=lambda x: (-x[0], x[1]))
        pick = [a for sc, i, a in scored if sc > 0][:4]
        out = pick or area[:4]
    if not out:
        for m in re.finditer(r"\b(?:using|use of|with the help of|by using)\s+([^.;:]{3,90})", " ".join(e["text"] for e in ctx["exps"] if e["idx"] in unit["exp_idx"]), re.I):
            for part in re.split(r",| and | or ", m.group(1)):
                part = re.sub(r"^(the|a|an|their|different|various|available|appropriate)\s+", "", part.strip(" ."), flags=re.I)
                if 2 < len(part) <= 40 and part.lower() not in ("learners", "them", "it") and cap(part) not in out: out.append(cap(part))
            if len(out) >= 4: break
        out = out[:4]
    if not out:
        subject = " ".join([ctx.get("name", ""), unit.get("title", ""), unit.get("focus", ""), text]).lower()
        subject_resources = (
            (r"soil|fertilis|nutrient|pH", ["soil samples", "fertiliser labels", "clean sampling containers", "crop plants"]),
            (r"irrigat|water conservation|water harvest", ["watering can", "water containers", "irrigation diagrams", "measuring jug"]),
            (r"vegetative propagation|cutting|graft|layer", ["healthy stem cuttings", "potting containers", "sharp knife (teacher-handled)", "water"]),
            (r"agroforest|natural regeneration|tree", ["tree seedlings or photographs", "farm boundary sketch", "measuring tape", "manila paper"]),
            (r"pest|disease|crop protection", ["pest photographs or specimens", "hand lens", "affected crop leaves", "recording sheets"]),
            (r"crop production structure|construction material|structure", ["wood poles or sticks", "string", "measuring tape", "manila paper"]),
            (r"agriculture|crop|farm|livestock", ["crop or livestock photographs", "farm tools", "manila paper", "learner's textbook"]),
        )
        for pattern, candidates in subject_resources:
            if re.search(pattern, subject, re.I):
                out = candidates; break
    if not out: out = ["Learner's textbook", "Exercise books", "manila paper", "locally available materials"]
    return out


def inquiry_for(unit, ctx=None):
    """Create one specific, reviewable KIQ when the source design has no linked KIQ."""
    title = str(unit.get("title") or "").strip()
    focus = str(unit.get("focus") or title).strip()
    text = f"{title} {focus} {(ctx or {}).get('name', '')}".lower()
    options = (
        (r"soil|fertilis|nutrient|pH", f"How can a farmer use {focus.lower()} to improve crop growth without damaging the soil?"),
        (r"irrigat|water conservation|water harvest", "Which water-conservation method would suit this farm, and why would it reduce water loss?"),
        (r"vegetative propagation|cutting|graft|layer", f"Why would a farmer choose {focus.lower()} instead of planting seed for this crop?"),
        (r"agroforest|natural regeneration|tree", f"How can {focus.lower()} help a Kenyan farm produce crops while protecting the soil?"),
        (r"pest|disease|crop protection", "How can a farmer identify and control a crop pest while protecting useful organisms?"),
        (r"crop production structure|construction material|structure", f"Which material is most suitable for a {focus.lower()} structure, and what makes it suitable?"),
        (r"agriculture|crop|farm|livestock", f"How can the farmer apply {focus.lower()} to improve production on a small farm?"),
    )
    for pattern, question in options:
        if re.search(pattern, text, re.I): return question
    return f"What evidence would show that learners have applied {focus.lower()} correctly?"


def store(con, ctx, units, generator, confidence, status="DRAFT", replace=False):
    probs = validate_units(ctx, units)
    if probs: raise ValueError("; ".join(probs))
    sid = ctx["id"]
    existing = con.execute("SELECT COUNT(*) c FROM teachable_unit WHERE sub_strand_id=?", (sid,)).fetchone()["c"]
    if existing and not replace: return False
    if existing: con.execute("DELETE FROM teachable_unit WHERE sub_strand_id=?", (sid,))
    sl = {s["letter"]: s["id"] for s in ctx["slos"]}
    ex = {e["idx"]: e["id"] for e in ctx["exps"]}
    kq = {k["idx"]: k["id"] for k in ctx["kiqs"]}
    for u in units:
        detail = {k: u.get(k) for k in ("focus", "outcomes", "assessment_kind", "stage", "enum")}
        detail["resources"] = u.get("resources") or resources_for(ctx, u)
        uid = con.execute("INSERT INTO teachable_unit(sub_strand_id,seq,title,detail,status,generator,confidence,created_at) VALUES(?,?,?,?,?,?,?,?)",
                          (sid, u["seq"], u["title"], db.j(detail), status, generator, confidence, db.now())).lastrowid
        for l in u["slo_letters"]: con.execute("INSERT INTO unit_slo VALUES(?,?,?)", (uid, sl[l], "ai_mapped"))
        for i in u["exp_idx"]: con.execute("INSERT INTO unit_experience VALUES(?,?,?)", (uid, ex[i], u.get("exp_basis", "ai_mapped")))
        for i in u.get("kiq_idx", []): con.execute("INSERT INTO unit_kiq VALUES(?,?)", (uid, kq[i]))
    con.commit()
    return True


def unit_links(con, unit_id):
    return {"slo": [r["id"] for r in con.execute("SELECT s.id FROM unit_slo u JOIN slo s ON s.id=u.slo_id WHERE u.unit_id=?", (unit_id,))],
            "exp": [dict(r) for r in con.execute("SELECT e.id,e.idx,e.text FROM unit_experience u JOIN experience e ON e.id=u.experience_id WHERE u.unit_id=? ORDER BY e.idx", (unit_id,))],
            "kiq": [dict(r) for r in con.execute("SELECT k.id,k.idx,k.text FROM unit_kiq u JOIN kiq k ON k.id=u.kiq_id WHERE u.unit_id=? ORDER BY k.idx", (unit_id,))],
            "slo_rows": [dict(r) for r in con.execute("SELECT s.id,s.letter,s.text,s.kind FROM unit_slo u JOIN slo s ON s.id=u.slo_id WHERE u.unit_id=? ORDER BY s.letter", (unit_id,))]}


def approve_units(con, sub_strand_id, approver):
    con.execute("UPDATE teachable_unit SET status='APPROVED', approved_by=?, approved_at=? WHERE sub_strand_id=?", (approver, db.now(), sub_strand_id))
    con.commit()
