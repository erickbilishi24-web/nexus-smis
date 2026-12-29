"""Learning-area families: how a lesson in this kind of subject is taught.

A small text classifier decides the family of ANY learning area from its name and the verbs of its own outcomes/experiences
(so an area the module has never seen - e.g. 'Coding', 'Hospitality' - still lands in the closest family). The family only
changes the *teaching moves* of the lesson steps; every outcome, experience and question still comes from the design."""
import os, re
import joblib
from . import models

FAMILIES = ["numeric", "language", "arts", "physical", "inquiry", "values", "general"]

NAME_RULES = [
    ("numeric", r"math|numeracy|number|accounting|statistic"),
    ("language", r"english|kiswahili|swahili|german|french|arabic|chinese|mandarin|kenyan sign|indigenous language|literacy|language|lugha"),
    ("arts", r"art|music|dance|drama|craft|creative|visual|theatre|poetry|sing"),
    ("physical", r"physical|sport|games|\bpe\b|\bphe\b|athletic|swimming|fitness"),
    ("inquiry", r"science|environment|agricult|nutrition|home science|technology|computer|coding|stem|pre-?tech|integrated"),
    ("values", r"religio|c\.?r\.?e|i\.?r\.?e|h\.?r\.?e|social studies|life skills|ethic|citizenship|moral|history|geograph|community service"),
]


def rule_family(area):
    a = (area or "").lower()
    for fam, rx in NAME_RULES:
        if re.search(rx, a): return fam
    return None


def _text(ctx):
    exp = " ".join(e["text"] for e in (ctx.get("exps") or [])[:6]); slo = " ".join(s["text"] for s in (ctx.get("slos") or [])[:4])
    return f"{ctx.get('learning_area', '')} {ctx.get('strand_name', '')} {ctx.get('name', '')} {slo} {exp}"[:1500]


def family_of(ctx):
    """-> (family, confidence). The area's name is decisive when it is recognised; otherwise the trained model decides from the text."""
    r = rule_family(ctx.get("learning_area"))
    if r: return r, 1.0
    m = _model()
    if m is None: return "general", 0.0
    vec, clf = m; p = clf.predict_proba(vec.transform([_text(ctx)]))[0]; i = int(p.argmax())
    return (clf.classes_[i], float(p[i])) if p[i] >= 0.45 else ("general", float(p[i]))


_m = {}


def _model():
    if "m" not in _m:
        try: _m["m"] = joblib.load(os.path.join(models.MODEL_DIR, "family.joblib"))
        except Exception: _m["m"] = None
    return _m["m"]


def train(examples):
    """examples: [(text, family)] -> saves the family model (called by train.corpus with every parsed design)."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    if len({f for _, f in examples}) < 2: return None
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True, stop_words="english"); X = vec.fit_transform([t for t, _ in examples])
    clf = LogisticRegression(C=5, max_iter=2000, class_weight="balanced").fit(X, [f for _, f in examples])
    os.makedirs(models.MODEL_DIR, exist_ok=True); joblib.dump((vec, clf), os.path.join(models.MODEL_DIR, "family.joblib")); _m.clear()
    return clf.score(X, [f for _, f in examples])


# ------------------------------------------------------------------------------------------ teaching moves per family
def organisation(fam):
    return {
        "physical": "Learning will take place on the playing field or in an open space. Learners will work in pairs, small groups and teams, with safety rules explained first.",
        "arts": "Learning will take place in the classroom, art room or open space. Learners will work individually, in pairs and in small groups and share their work.",
        "inquiry": "Learning will take place in the classroom and in the school compound, garden or laboratory where the activity requires. Learners will work in groups.",
        "language": "Learning will take place in the classroom. Learners will work individually, in pairs and in small groups, listening, speaking, reading and writing.",
        "values": "Learning will take place in the classroom or a quiet space. Learners will work individually, in pairs and in groups and share their thoughts respectfully.",
    }.get(fam)


def steps(fam, focus, exp1, res, kiq, prev_t, unit_title, lower1):
    """Return (s1, s2, s3, s4) for non-numeric families, or None to keep the default steps."""
    ex = lower1(exp1) + ("" if exp1.endswith(".") else ".")
    rs = ", ".join(res[:3]).lower()
    q = (f'Ask the key inquiry question: "{kiq[0]}" and note learners\' ideas.' if kiq else "Ask learners to explain what they are doing and why.")
    link = f"Recall the previous lesson on {lower1(prev_t)} with one question." if prev_t else f"Ask one question on what learners already know about {lower1(unit_title)}."
    if fam == "language":
        return ([link, f"Present a short model (a spoken text, read-aloud passage, picture or example) showing how to {focus}, using {rs}.", "Ask comprehension questions and invite two or three responses."],
                [f"Learners, in pairs or groups, {ex}", "Move round listening to learners and noting pronunciation, vocabulary and sentence errors.", q, "Model the correct form and let learners repeat or rewrite it."],
                [f"Individually, learners {focus}: speaking, reading aloud or writing a short piece of their own.", "Learners record their work in their exercise books.", "Move round to support learners who need help; assess through oral and written responses."],
                ["Learners share their speaking or writing with a partner or the class.", "Classmates give one positive comment and one suggestion.", "Learners correct their work using the feedback.", f"Selected learners present how they {focus}."])
    if fam == "arts":
        return ([link, f"Demonstrate or play an example that shows how to {focus}, using {rs}.", "Ask learners to describe what they see, hear or notice."],
                [f"Learners, in groups, explore materials and techniques: {ex}", "Move round asking: \"What are you making? Why did you choose it? What will you try next?\"", q, "Show the correct technique or safe handling of tools where needed."],
                [f"Individually, learners create their own piece to {focus}, using {rs}.", "Learners keep their work in a portfolio or notebook.", "Move round to encourage and support; assess using the checklist and observation."],
                ["Learners display or perform their work (gallery walk or class performance).", "Learners appreciate each other's work and say what they like and why.", "Learners improve their work using the comments received.", "Learners tidy up and store materials."])
    if fam == "physical":
        return (["Lead a short warm-up (jogging, stretching, mobility) and remind learners of the safety rules.", link, f"Demonstrate the skill of how to {focus}, naming the key points, using {rs}."],
                [f"In groups or teams, learners practise the skill step by step: {ex}", "Move round correcting body position and technique; give praise and one tip each time.", q, "Check that the area and equipment are safe before each drill."],
                [f"Learners apply the skill in a modified game, relay or small-sided activity to {focus}.", "Rotate roles so everyone takes part; observe fair play and teamwork.", "Assess using the observation checklist."],
                ["Lead a cool-down and stretching.", "Learners say what they did well and what to improve.", "Learners show the skill once more to the class.", "Learners return the equipment and observe hygiene."])
    if fam == "inquiry":
        return ([link, f"Show a real object, picture, sample or short demonstration related to how to {focus}, using {rs}.", "Ask learners what they observe and what they wonder about."],
                [f"In groups, learners investigate and observe: {ex}", "Move round asking: \"What do you see? What do you think will happen? How can we find out?\"", q, "Guide learners to record observations accurately."],
                [f"Learners carry out the task to {focus} and record results in a table, drawing or notes.", "Learners follow safety and hygiene rules throughout.", "Move round to support; assess using the observation checklist and recorded results."],
                ["Groups share findings and compare them.", "Learners explain what the results show and link them to daily life.", "Learners correct their records using feedback.", f"Selected learners report how they {focus}."])
    if fam == "values":
        return ([link, f"Introduce the lesson with a short story, passage, song or real-life situation linked to how to {focus}, using {rs}.", "Ask learners what they notice and how it makes them feel."],
                [f"In groups, learners discuss and share ideas: {ex}", "Move round listening to learners' views and keeping the discussion respectful.", q, "Help learners link the message to their own lives."],
                [f"Individually, learners reflect and show how to {focus} in their own life, in writing, drawing or role play.", "Learners record their thoughts in their exercise books.", "Move round to guide and listen; assess through discussion and the work produced."],
                ["Learners share their reflections or role plays with the class.", "Learners appreciate others' views.", "Learners state one thing they will do differently.", "Close with a short reflection or prayer/pledge as appropriate."])
    return None
