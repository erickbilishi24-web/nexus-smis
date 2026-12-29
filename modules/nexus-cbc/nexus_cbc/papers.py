"""Assignments and assessments (learner paper + teacher-only marking material).

Every question is built from ONE selected teachable unit of the active curriculum design (its outcomes, experiences and inquiry questions);
nothing outside the selected coverage is introduced. Marks always add up to the requested total, and the marking scheme is generated
from the same question objects, so the paper and the scheme cannot contradict each other.
With an AI service configured, `LLMPaper` writes richer questions/answers - they must pass the same validation or the template path is used.
"""
import json, re
from . import units as U

ASSIGNMENT_TYPES = ["Written Assignment", "Research Assignment", "Project-Based Assignment", "Practical Assignment", "Individual Assignment", "Group Assignment", "Home-Based Assignment"]
ASSESSMENT_TYPES = ["Formative Assessment", "Topic Assessment", "Sub-strand Assessment", "End-of-Strand Assessment", "End-of-Term Assessment", "Practical Assessment", "Performance-Based Assessment"]
DIFFICULTY = ["Easy", "Medium", "Hard", "Mixed"]
LEVELS = ["Knowledge", "Understanding", "Application", "Practical skill"]
WEIGHT = {"easy": 1, "medium": 2, "hard": 3}


def low1(t): t = (t or "").strip().rstrip("."); return t[:1].lower() + t[1:]
def cap1(t): t = (t or "").strip(); return t[:1].upper() + t[1:]


def split_marks(total, weights):
    """Integer marks >=1 per item summing exactly to total, proportional to weights (largest remainder)."""
    n = len(weights)
    if n == 0: return []
    if total < n: raise ValueError(f"total marks ({total}) must be at least the number of questions ({n})")
    tw = sum(weights); raw = [total * w / tw for w in weights]
    m = [max(1, int(x)) for x in raw]
    while sum(m) < total: i = max(range(n), key=lambda i: raw[i] - m[i]); m[i] += 1
    while sum(m) > total: i = max((i for i in range(n) if m[i] > 1), key=lambda i: m[i] - raw[i]); m[i] -= 1
    return m


def _difficulty_plan(n, difficulty, dist):
    """List of n difficulty labels, easy -> hard (question progression)."""
    d = (difficulty or "Mixed").lower()
    if d in WEIGHT: return [d] * n
    dist = dist or {"easy": 40, "medium": 40, "hard": 20}
    tot = sum(dist.values()) or 100
    counts = {k: int(n * dist.get(k, 0) / tot) for k in WEIGHT}
    while sum(counts.values()) < n: counts[max(WEIGHT, key=lambda k: n * dist.get(k, 0) / tot - counts[k])] += 1
    return ["easy"] * counts["easy"] + ["medium"] * counts["medium"] + ["hard"] * counts["hard"]


def _pool(ctxs_units, links_of):
    """Question sources, in curriculum order: for each selected unit its outcomes, then an experience, then the inquiry question."""
    pool = []
    for ctx, u in ctxs_units:
        d = u["detail"]; o = d["outcomes"]; lk = links_of[u["id"]]
        slo = ",".join(x["letter"] for x in lk["slo_rows"])
        pool.append(dict(level="Knowledge", unit=u, ctx=ctx, text=o["knowledge"], slo=slo))
        pool.append(dict(level="Understanding", unit=u, ctx=ctx, text=(lk["kiq"][0]["text"] if lk["kiq"] else o["knowledge"]), slo=slo, kiq=bool(lk["kiq"])))
        pool.append(dict(level="Application", unit=u, ctx=ctx, text=o["skill"], slo=slo))
        if lk["exp"]: pool.append(dict(level="Practical skill", unit=u, ctx=ctx, text=lk["exp"][0]["text"], slo=slo, exp=True))
    return pool


def _stem(item, kind, difficulty, ptype=""):
    t, u = item["text"], item["unit"]["title"]
    if item["level"] == "Knowledge":
        s = f"{cap1(t)}. (Lesson: {u})" if difficulty == "easy" else f"In your own words, show that you can {low1(t)}. Give an example from the lesson on {low1(u)}."
    elif item["level"] == "Understanding":
        s = (cap1(t) if item.get("kiq") else f"Explain how you would {low1(t)}.") + (" Give reasons for your answer." if difficulty != "easy" else "")
    elif item["level"] == "Application":
        s = f"Use what you learnt in '{u}' to {low1(t)} in a real-life situation of your choice." if difficulty != "easy" else f"{cap1(t)}."
        if difficulty == "hard": s += " Justify each step you take."
    else:
        s = f"Carry out this activity and record what you did: {low1(t)}."
    if kind == "assignment" and ptype:
        if "Research" in ptype: s = "Research and report: " + low1(s)
        elif "Project" in ptype: s = "Project task: " + low1(s)
        elif "Group" in ptype: s = "As a group, " + low1(s)
    return s


def _criteria(item, marks):
    """Marking points for one question that add up to `marks`. Criterion wording comes from the curriculum text; no model answers are invented."""
    o = low1(item["text"])
    base = {"Knowledge": [("Correct identification/statement of the required content: " + o, 2), ("Relevant example from the lesson", 1), ("Clear presentation", 1)],
            "Understanding": [("Shows understanding of: " + o, 2), ("Gives a reason or explanation", 2), ("Uses correct terms", 1)],
            "Application": [("Selects the correct approach to: " + o, 1), ("Carries it out accurately in the situation chosen", 2), ("Justifies or checks the result", 1)],
            "Practical skill": [("Follows the activity as described in the curriculum design", 1), ("Safe, correct use of materials/tools", 1), ("Records results or observations", 1)]}[item["level"]]
    ms = split_marks(marks, [w for _, w in base[:marks]] if marks < len(base) else [w for _, w in base])
    pts = base[:len(ms)]
    return [{"point": p, "marks": m} for (p, _), m in zip(pts, ms)]


def build(kind, ctxs_units, links_of, *, n_questions, total_marks, difficulty="Mixed", distribution=None, ptype="", practical=False):
    """-> (questions, teacher_material). Raises ValueError when the request cannot be met honestly."""
    n_questions, total_marks = int(n_questions), int(total_marks)
    if n_questions < 1: raise ValueError("number of questions must be at least 1")
    pool = _pool(ctxs_units, links_of)
    if not pool: raise ValueError("selected coverage has no teachable units")
    if practical: pool = [p for p in pool if p["level"] in ("Practical skill", "Application")] or pool
    diffs = _difficulty_plan(n_questions, difficulty, distribution)
    marks = split_marks(total_marks, [WEIGHT[d] for d in diffs])
    # spread the questions across the selected units in order, then cycle through that unit's items
    per_unit = {}
    for p in pool: per_unit.setdefault(p["unit"]["id"], []).append(p)
    order = [per_unit[u["id"]] for _, u in ctxs_units if u["id"] in per_unit]
    if len(order) > n_questions:                      # a wide coverage range: sample units evenly so every part of the range is assessed in order
        order = [order[min(len(order) - 1, round(i * len(order) / n_questions))] for i in range(n_questions)]
    picks, k = [], 0
    while len(picks) < n_questions:
        for grp in order:
            if len(picks) >= n_questions: break
            picks.append(grp[(k // len(order)) % len(grp)])
        k += len(order)
    qs, mat = [], []
    for i, (it, d, m) in enumerate(zip(picks, diffs, marks), 1):
        q = {"no": i, "text": _stem(it, kind, d, ptype), "marks": m, "level": it["level"], "difficulty": d, "unit_id": it["unit"]["id"], "unit_title": it["unit"]["title"],
             "sub_strand": it["ctx"]["name"], "slo": it["slo"]}
        qs.append(q); mat.append({"no": i, "marks": m, "level": it["level"], "criteria": _criteria(it, m), "source": f"{it['ctx']['name']} - {it['unit']['title']}"})
    return qs, mat


def validate(qs, mat, total_marks, allowed_unit_ids):
    p = []
    if sum(q["marks"] for q in qs) != int(total_marks): p.append("question marks do not add up to the total marks")
    if len(qs) != len(mat): p.append("marking scheme does not cover every question")
    for q, m in zip(qs, mat):
        if q["no"] != m["no"] or q["marks"] != m["marks"]: p.append(f"Q{q['no']}: marking scheme contradicts the question")
        if sum(c["marks"] for c in m["criteria"]) != m["marks"]: p.append(f"Q{q['no']}: marking points do not sum to the question marks")
        if q["unit_id"] not in allowed_unit_ids: p.append(f"Q{q['no']}: outside the selected coverage")
    return p


def teacher_material(ctxs, qs, mat, kind, rubric_rows, practical, comps):
    t = {"marking_scheme": mat,
         "guidance": ["Marks are awarded for each marking point shown; award part marks where only part of a point is met.",
                      "Accept any correct response that meets the curriculum outcome, including answers different from your own example.",
                      "Marks are never carried over between questions."]}
    t["rubric"] = [dict(r) for r in rubric_rows] if rubric_rows else []
    t["rubric_levels"] = ["Exceeds Expectations", "Meets Expectations", "Approaches Expectations", "Below Expectations"]
    if kind == "assessment":
        t["checklist"] = [{"outcome": q["text"][:140], "unit": q["unit_title"], "level": q["level"]} for q in qs] if practical else []
        t["competency_matrix"] = [{"competency": c, "questions": [q["no"] for q in qs]} for c in (comps or [])[:6]]
        t["feedback_guide"] = ["Return marked scripts within the week and discuss the questions most learners lost marks on.",
                               "Group learners by achievement level (EE/ME/AE/BE) and plan support or extension for each group.",
                               "Record results in the learner progress record; do not publish rankings."]
    return t


class LLMPaper:
    """Optional AI path: richer questions and model answers for the SAME selected units. Output is validated like the template path."""
    SYSTEM = "You write assessment items for ONE set of Kenyan CBC teachable units. Use only the supplied outcomes. JSON only."
    def __init__(self, transport): self.transport = transport
    def questions(self, kind, ctxs_units, links_of, qs, mat, grade, area):
        ask = ("Rewrite each question for the grade, keeping the same number, marks and level, and add 'expected' (list of marking points that sum to the marks as {point,marks}). "
               "Return {\"questions\":[{\"no\":1,\"text\":\"\",\"criteria\":[{\"point\":\"\",\"marks\":1}]}]}.\n" +
               json.dumps({"grade": grade, "learning_area": area, "kind": kind, "units": [u["title"] for _, u in ctxs_units], "draft": [{"no": q["no"], "text": q["text"], "marks": q["marks"], "level": q["level"]} for q in qs]}))
        r = json.loads(re.search(r"\{.*\}", self.transport(self.SYSTEM, ask), re.S).group(0))
        by = {x["no"]: x for x in r["questions"]}
        for q, m in zip(qs, mat):
            x = by.get(q["no"])
            if x and x.get("text") and x.get("criteria") and sum(c["marks"] for c in x["criteria"]) == q["marks"]:
                q["text"] = x["text"]; m["criteria"] = [{"point": c["point"], "marks": int(c["marks"])} for c in x["criteria"]]
        return qs, mat
