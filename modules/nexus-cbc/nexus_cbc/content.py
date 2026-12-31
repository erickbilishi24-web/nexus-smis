"""Lesson-content generation: lesson plan, notes and assessment content for ONE approved teachable unit.
LLM path gives rich content; the deterministic path builds a complete, curriculum-grounded plan from the official
learning experience, KIQ, competencies, values and PCIs (generic wording, flagged as such)."""
import json, re
from . import units as U
from .units import cap, stems, strip_tail, to_gerund_phrase

CONTEXT_HINTS = [
    (r"\b(money|cheques?|profit|loss|discount|commission|bills?|prices?|shillings?)\b", "Use Kenyan shillings, market stalls, shops and receipts as examples."),
    (r"\b(speed|distance|journey|clocks?|time)\b", "Use the journey from home to school and school bell times as examples."),
    (r"\b(area|perimeter|length|volume|capacity|containers?)\b", "Use the classroom, school compound, containers and farm plots as examples."),
    (r"\b(data|graphs?|pictographs?|pie charts?|frequency)\b", "Collect data from the class (e.g. favourite fruit, mode of travel to school) as examples."),
    (r"\b(temperature|weather|thermometers?)\b", "Use the weather in the school compound and body temperature as examples."),
]


def pick_notes(notes, text, k=1):
    """Choose the official competency/value/PCI sentence(s) that best match the activity (so integration is natural)."""
    ts = stems(text)
    scored = []
    for it in notes:
        scored.append((len(ts & stems(it)), it))
    scored.sort(key=lambda x: -x[0])
    return [it for sc, it in scored[:k]] if scored else []


def lower1(s): return s[:1].lower() + s[1:] if s else s


def clean_outcome_label(text):
    """Remove category labels from learner-facing outcome statements."""
    return re.sub(r"^\s*(?:knowledge|skill|attitude)\s*:\s*", "", str(text or ""), flags=re.I).strip()


def heuristic_lesson(ctx, unit, prev_unit, next_unit, links):
    d = unit["detail"]; o = d["outcomes"]
    exps = [e["text"] for e in links["exp"]]
    exp1 = exps[0] if exps else f"{lower1(d['focus'])}"
    kiq = [k["text"] for k in links["kiq"]] or [U.inquiry_for({"title": unit["title"], "focus": d["focus"]}, ctx)]
    res = d.get("resources") or U.resources_for(ctx, {"title": unit["title"], "focus": d["focus"], "exp_idx": [e["idx"] for e in links["exp"]]})
    focus = lower1(d["focus"]).rstrip(". ")
    act_text = " ".join(exps) + " " + d["focus"]
    ctxhint = next((h for rx, h in CONTEXT_HINTS if re.search(rx, act_text, re.I)), "")
    comp = pick_notes(ctx["competencies"], act_text)
    val = pick_notes(ctx["values_"], act_text)
    pci = pick_notes(ctx["pcis"], act_text)
    link = ctx["links"][:1]
    prev_t = prev_unit["title"] if prev_unit else None
    next_t = next_unit["title"] if next_unit else None
    stage = d.get("stage")
    from .learn import pedagogy as PED
    fam, _fc = PED.family_of(ctx)
    c = {"title": unit["title"], "outcomes": [clean_outcome_label(o["knowledge"]), clean_outcome_label(o["skill"]), clean_outcome_label(o["attitude"])], "kiq": kiq, "resources": res,
         "organisation": "Learning will take place in the classroom (or the school compound where the activity requires). Learners will work individually, in pairs and in small groups."}
    c["introduction"] = [
        (f"Link the lesson to the previous lesson on: {prev_t}" if prev_t else f"Link the lesson to what learners already know about {ctx['name'].lower()} from earlier work"),
        f"State the lesson intention: today learners will work with {focus}.",
    ]
    s1 = [
        (f"Ask a recall question: \"What did we learn in the previous lesson on {lower1(prev_t)}?\" Expected response: learners briefly state the main idea of the previous lesson." if prev_t
         else f"Ask a recall question on prior knowledge needed for {lower1(unit['title'])}. Expected response: learners state what they already know."),
        f"Show one clear introductory example or demonstration involving {focus}, using {', '.join(res[:3]).lower()}.",
        "Ask learners to describe what they observe and invite two or three responses.",
    ]
    s2 = [f"Group the learners and guide them through this activity: {lower1(exp1)}" + ("" if exp1.endswith(".") else "."),
          "Move round the groups asking: \"What are you doing? Why? How can you check your answer?\"",
          ("Ask the key inquiry question: \"" + kiq[0] + "\" and note learners' ideas on the board." if kiq else "Ask learners to explain each step they take."),
          "Listen for common errors and clarify misconceptions by modelling the correct procedure.",
          "Expected learner actions: learners carry out the activity in turns, record their results and explain their reasoning to the group."]
    if ctxhint: s2.append(ctxhint)
    s3 = [f"Individually or in groups, learners work with {focus}. Give 3 to 5 graded tasks, starting with simple ones and moving to real-life situations.",
          "Learners record their work in their exercise books or on manila paper.",
          "Move round to observe and support learners who need help; assess using the exercises and observation."]
    s4 = ["Groups exchange their work and compare answers.",
          "Learners explain their reasoning and justify their responses to the class.",
          "Learners correct errors with teacher and peer feedback.",
          f"Selected learners demonstrate their work with {focus} to the class."]
    integ = []
    if comp: integ.append("Core competency: " + comp[0])
    if val: integ.append("Value: " + val[0])
    if pci: integ.append("PCI: " + pci[0])
    if link: integ.append("Link to other learning areas: " + link[0])
    alt = PED.steps(fam, focus, exp1, res, kiq, prev_t, unit["title"], lower1)
    if alt: s1, s2, s3, s4 = alt; c["organisation"] = PED.organisation(fam) or c["organisation"]
    if alt and ctxhint: s2.append(ctxhint)
    c["family"] = fam
    from .learn import activities as ACT
    acts = ACT.activities(ctx, unit["title"], focus, fam, res, ctxhint)
    s2 = [x for x in s2 if x != ctxhint]            # the context now lives inside the learner activity
    s1, s2, s3, s4 = ACT.infuse((s1, s2, s3, s4), acts, comp, val, pci, link)
    c["steps"] = [("STEP 1 – START AND SHOW", s1), ("STEP 2 – TRY IT TOGETHER", s2), ("STEP 3 – HAVE A GO", s3), ("STEP 4 – SHARE AND IMPROVE", s4)]
    c["integration"] = []       # v0.5.2: competencies, values, PCIs and links are infused in the development steps
    c["integrated"] = integ     # kept for audit / the teacher's checking only; not printed as a separate section
    c["conclusion"] = [f"Ask learners to share what they have learnt about {lower1(unit['title'])} and to correct or demonstrate one example.",
                       "Assess them based on their responses.", "Conclude by emphasising the main points."]
    c["extended"] = [f"Learners practise working with {focus} at home or using locally available materials, and be ready to share in the next lesson" +
                     (f" ({next_t})." if next_t else ".")]
    c["generator"] = "heuristic-v1"
    return c


class LLMContent:
    """Rich content via LLM; same JSON shape as heuristic_lesson. transport(system,user)->text."""
    SYSTEM = ("You are a Kenyan CBC teacher-trainer writing a practical lesson plan for ONE teachable unit. Use only the supplied official curriculum "
              "information; never claim anything is official that is not. Realistic Kenyan classroom contexts only where relevant. JSON only.")

    def __init__(self, transport): self.transport = transport

    def lesson(self, ctx, unit, prev_unit, next_unit, links):
        d = unit["detail"]
        prompt = json.dumps({"grade": ctx["grade"], "learning_area": ctx["learning_area"], "strand": ctx["strand_name"], "sub_strand": ctx["name"],
                             "unit": unit["title"], "unit_focus": d["focus"], "three_outcomes": d["outcomes"],
                             "official_experiences": [e["text"] for e in links["exp"]], "official_kiq": [k["text"] for k in links["kiq"]],
                             "resources": d.get("resources"), "competencies": ctx["competencies"], "values": ctx["values_"], "pcis": ctx["pcis"],
                             "links": ctx["links"], "previous_unit": prev_unit and prev_unit["title"], "next_unit": next_unit and next_unit["title"]})
        ask = ("Return JSON with keys: title, outcomes (3), kiq (list), resources (list), organisation, introduction (list), "
               "steps (list of 4 [name, [lines]] named STEP 1 – START AND SHOW (prior link, one recall question with expected answer, intention, one example), "
               "STEP 2 – TRY IT TOGETHER (guided activity from the official experience, teacher questions, expected responses, misconceptions), "
               "STEP 3 – HAVE A GO (specific tasks with answers), STEP 4 – SHARE AND IMPROVE), integration (list, natural competency/value/PCI use), "
               "conclusion (list), extended (list, ONE activity). Never write a reflection.\n" + prompt)
        txt = self.transport(self.SYSTEM, ask)
        c = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
        c["steps"] = [tuple(s) for s in c["steps"]]
        c["outcomes"] = [clean_outcome_label(x) for x in c.get("outcomes", [])]
        c["generator"] = "llm"
        return c


def validate_lesson(c):
    p = []
    if len(c.get("outcomes", [])) != 3: p.append("lesson must have exactly three outcomes")
    if len(c.get("steps", [])) != 4: p.append("lesson must have four development steps")
    if any(k.lower().startswith("reflection") for k in c): p.append("AI-written reflection present")
    if any("reflection" in str(st[0]).lower() for st in c.get("steps", [])): p.append("AI-written reflection present")
    if re.search(r"lesson was (a )?success|learners (understood|enjoyed|grasped)|more practice is (required|needed)", json.dumps(c), re.I): p.append("generic AI reflection statement present")
    return p


def notes_outline(ctx, unit, links):
    d = unit["detail"]
    kv = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{4,}", unit["title"] + " " + d["focus"]) if w.lower() not in U.STOP][:6]
    return {"title": unit["title"], "intro": f"These notes support the lesson '{unit['title']}' in {ctx['name']} (Grade {ctx['grade']} {ctx['learning_area']}).",
            "outcomes": [clean_outcome_label(d["outcomes"]["knowledge"]), clean_outcome_label(d["outcomes"]["skill"]), clean_outcome_label(d["outcomes"]["attitude"])],
            "key_terms": sorted(set(kv), key=str.lower), "activities": [e["text"] for e in links["exp"]],
            "kiq": [k["text"] for k in links["kiq"]], "generator": "outline"}


class LLMNotes:
    SYSTEM = "You write grade-appropriate lesson notes for ONE teachable unit of the Kenyan CBC. Be accurate; use worked examples; JSON only."
    def __init__(self, transport): self.transport = transport
    def notes(self, ctx, unit, links):
        base = notes_outline(ctx, unit, links)
        ask = ("Return JSON: {\"sections\":[{\"heading\":\"\",\"paragraphs\":[\"\"],\"worked_examples\":[{\"question\":\"\",\"solution\":\"\"}]}],\"practice\":[{\"question\":\"\",\"answer\":\"\"}],\"key_terms\":[{\"term\":\"\",\"meaning\":\"\"}]}.\n" + json.dumps(base))
        txt = self.transport(self.SYSTEM, ask)
        r = json.loads(re.search(r"\{.*\}", txt, re.S).group(0)); base.update(r); base["generator"] = "llm"; return base


def assessment_tools(ctx, unit, links):
    d = unit["detail"]; o = d["outcomes"]
    rub = ctx.get("rubric") or []
    ts = stems(d["focus"] + " " + unit["title"])
    best = sorted(rub, key=lambda r: -len(ts & stems(r["indicator"])))[:2] if rub else []
    focus = lower1(d["focus"])
    return {
        "oral": [f"Which words or steps would you use to {focus}?", f"Explain to your partner how you {focus}.", "Why is this useful in everyday life?"],
        "written": [f"Task 1 (knowledge): {o['knowledge']}.", f"Task 2 (skill): {o['skill']} - three graded examples set by the teacher.",
                    f"Task 3 (application): use the skill in one real-life situation."],
        "practical": [f"Learners {focus} using locally available materials while the teacher observes."],
        "checklist": [("Knowledge", o["knowledge"]), ("Skill", o["skill"]), ("Attitude", o["attitude"])],
        "rubric": best, "exit_ticket": [f"One thing I learnt about {lower1(unit['title'])}:", "One thing I still find difficult:"],
        "marking": ["Award 2 marks for correct method, 1 mark for the correct answer, 1 mark for clear presentation (adapt to the task set).",
                    "Record achievement against the rubric levels: Exceeds, Meets, Approaches, Below Expectations."],
        "note": "Question stems are linked to the lesson outcomes; the teacher sets the numbers/examples. The rubric rows are the official KICD indicators.",
    }


# ------------------------------------------------------------------ topic-level documents (assignment, topic assessment, journal)
def _topic_name(ctxs): return "; ".join(c["name"] for c in ctxs)


def assignment_parts(ctx, units, links_by_unit):
    """Take-home assignment for one sub-strand. Every task is derived from the stored teachable units and the official
    outcomes/experiences; the teacher sets numbers/examples. Nothing outside the curriculum design is introduced."""
    parts = {"Instructions to the learner": ["Write your name, admission number and class in the space provided.",
                                             "Answer all tasks. Show your working or evidence clearly.",
                                             "Submit on or before the date set by your teacher."]}
    tasks = []
    for u in units:
        o = u["detail"]["outcomes"]
        tasks.append(f"Lesson {u['seq']} - {u['title']}: {o['skill']}.")
    parts["Tasks (one per lesson of the sub-strand)"] = tasks
    exps = [e["text"] for e in ctx["exps"]]
    if exps: parts["Application task (choose one learning experience from the curriculum design)"] = [f"{i}. {t}" for i, t in enumerate(exps[:3], 1)]
    parts["Specific learning outcomes assessed"] = [f"{s['letter']}) {s['text']}" for s in ctx["slos"]]
    parts["Marking guidance"] = ["Share the marks among the tasks as set by the teacher (total to be written in the box on the submission sheet).",
                                 "Record achievement against the rubric levels: Exceeds, Meets, Approaches, Below Expectations."]
    return parts


def topic_assessment_parts(ctx, units, links_by_unit):
    parts = {}
    for u in units:
        a = assessment_tools(ctx, u, links_by_unit[u["id"]])
        parts[f"Lesson {u['seq']}: {u['title']} - oral"] = a["oral"]
        parts[f"Lesson {u['seq']}: {u['title']} - written"] = a["written"]
        parts[f"Lesson {u['seq']}: {u['title']} - practical"] = a["practical"]
    parts["Marking guidance"] = ["Award marks per task as set by the teacher; record achievement against the official rubric levels below."]
    return parts


def journal_rows(scheme_rows, unit_titles):
    out = []
    for r in scheme_rows:
        out.append({"wk": r["wk"], "lsn": r["lsn"], "substrand": r["substrand"], "lesson_taught": unit_titles.get(r["_unit_id"], ""),
                    "date": "", "what_went_well": "", "challenges": "", "learner_response": "", "action_to_take": ""})
    return out
