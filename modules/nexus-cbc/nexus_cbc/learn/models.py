"""Small trainable models. Pure scikit-learn; models are saved as joblib files and can be retrained at any time."""
import json, os, re, time
import numpy as np
import joblib
from sklearn.feature_extraction import DictVectorizer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score, StratifiedKFold
from scipy.sparse import hstack, csr_matrix
from . import seed

MODEL_DIR = os.environ.get("NEXUS_MODEL_DIR", os.path.join(os.path.dirname(__file__), "models"))
CONTENT_ROLES = ["strand", "substrand", "slo", "experience", "kiq", "note", "other"]
CODE = re.compile(r"^\s*\d+(\.\d+)+\.?\b")


def norm_header(t):
    t = re.sub(r"[\uf0b7\uf0a7\u2022●]", " ", t or "")
    return re.sub(r"\s+", " ", t.replace("\n", " ")).strip().lower()


# ----------------------------------------------------------------------------- header model
class HeaderModel:
    def __init__(self):
        self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True)
        self.clf = LogisticRegression(C=8, max_iter=2000, class_weight="balanced")
        self.n = 0; self.cv = None

    def fit(self, examples):
        """examples: list of (header_text, role)"""
        self._examples = list(examples)[:20000]
        X = [norm_header(t) for t, _ in examples]; y = [r for _, r in examples]
        M = self.vec.fit_transform(X); self.clf.fit(M, y); self.n = len(y)
        try:
            k = min(5, min(np.bincount([seed.ROLES.index(r) for r in y if r in seed.ROLES]).clip(1)))
            if k >= 2: self.cv = float(cross_val_score(LogisticRegression(C=8, max_iter=2000, class_weight="balanced"), M, y, cv=StratifiedKFold(k, shuffle=True, random_state=0)).mean())
        except Exception: self.cv = None
        return self

    def predict(self, text):
        t = norm_header(text)
        if not t: return "other", 0.0
        p = self.clf.predict_proba(self.vec.transform([t]))[0]; i = int(p.argmax())
        return self.clf.classes_[i], float(p[i])

    def proba(self, text):
        t = norm_header(text)
        p = self.clf.predict_proba(self.vec.transform([t]))[0]
        return dict(zip(self.clf.classes_, p))


# ----------------------------------------------------------------------------- content model
Q_WORD = re.compile(r"^\s*(why|how|what|which|where|when|who|can|do|does|is|are)\b", re.I)


def shape(text):
    """Layout-independent cues that tell what kind of cell this is."""
    t = text or ""; s = t.strip(); lines = [l for l in s.split("\n") if l.strip()]
    first = s[:200]
    return {
        "code": 1.0 if CODE.match(s) else 0.0,
        "code3": 1.0 if re.match(r"^\s*\d+\.\d+\.\d+", s) else 0.0,
        "code1": 1.0 if re.match(r"^\s*\d+\.0\b", s) else 0.0,
        "lessons_cue": 1.0 if re.search(r"\b\d+\s*(lessons?|periods?)\b|\(\s*\d+\s*l", s, re.I) else 0.0,
        "by_end": 1.0 if re.search(r"by\s+the\s+end\s+of\s+(the\s+)?(sub[\s-]*strands?|lesson|strand)", first, re.I) else 0.0,
        "guided": 1.0 if re.search(r"(learners?\s+(is|are|to)\s+guided|guided\s+to|learners?\s+(in|to)\s|in\s+(pairs|groups|turns))", first, re.I) else 0.0,
        "bullets": float(len(re.findall(r"(?m)^\s*[●•▪◦\uf0b7\uf0a7\-–]\s*\S", s))),
        "lettered": float(len(re.findall(r"(?m)^\s*\(?[a-h][\).]\s+\S", s))),
        "numbered_q": float(len(re.findall(r"(?m)^\s*\d+[\).]\s+\S", s))),
        "qmarks": float(s.count("?")),
        "wh_start": 1.0 if Q_WORD.match(s) or re.match(r"^\s*\d+[\).]\s*(why|how|what|which|where|when|who)\b", s, re.I) else 0.0,
        "note_head": 1.0 if re.match(r"^\s*(core\s+compet|values?\b|pertinent|pcis?\b|link\s*s?\s+to|suggested\s+community|community\s+service)", s, re.I) else 0.0,
        "loglen": float(np.log1p(len(s))), "nlines": float(np.log1p(len(lines))),
        "upper": float(sum(c.isupper() for c in s[:60]) / max(1, len(s[:60]))),
        "short": 1.0 if len(s) < 60 else 0.0,
        "verb_start": 1.0 if re.match(r"^\s*(identify|use|state|explain|describe|draw|read|write|sing|play|listen|speak|demonstrate|appreciate|apply|perform|create|compare|solve|name|construct|measure|work)\b", s, re.I) else 0.0,
    }


class ContentModel:
    def __init__(self):
        self.dv = DictVectorizer(); self.tw = TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=6000, sublinear_tf=True, lowercase=True)
        self.clf = LogisticRegression(C=4, max_iter=3000, class_weight="balanced"); self.n = 0; self.cv = None

    def _X(self, texts, fit=False):
        sh = [shape(t) for t in texts]; tx = [(t or "")[:400] for t in texts]
        A = self.dv.fit_transform(sh) if fit else self.dv.transform(sh)
        B = self.tw.fit_transform(tx) if fit else self.tw.transform(tx)
        return hstack([A, B]).tocsr()

    def fit(self, examples):
        """examples: list of (cell_text, role in CONTENT_ROLES)"""
        self._examples = list(examples)[:60000]
        X = self._X([t for t, _ in examples], fit=True); y = [r for _, r in examples]
        self.clf.fit(X, y); self.n = len(y)
        try:
            k = int(min(5, np.bincount([CONTENT_ROLES.index(r) for r in y]).clip(0)[np.bincount([CONTENT_ROLES.index(r) for r in y]) > 0].min()))
            if k >= 2: self.cv = float(cross_val_score(LogisticRegression(C=4, max_iter=3000, class_weight="balanced"), X, y, cv=StratifiedKFold(k, shuffle=True, random_state=0)).mean())
        except Exception: self.cv = None
        return self

    def proba(self, texts):
        if not texts: return []
        P = self.clf.predict_proba(self._X(texts)); cl = list(self.clf.classes_)
        return [{r: float(p[cl.index(r)]) if r in cl else 0.0 for r in CONTENT_ROLES} for p in P]


# ----------------------------------------------------------------------------- persistence
def _path(n): return os.path.join(MODEL_DIR, n)


def save(header=None, content=None, log=None):
    os.makedirs(MODEL_DIR, exist_ok=True)
    if header: joblib.dump(header, _path("header.joblib"))
    if content: joblib.dump(content, _path("content.joblib"))
    if log is not None:
        old = []
        try: old = json.load(open(_path("training_log.json")))
        except Exception: pass
        json.dump(old + [dict(log, at=time.strftime("%Y-%m-%d %H:%M:%S"))], open(_path("training_log.json"), "w"), indent=1)
    _cache.clear()


_cache = {}


def header_model():
    if "h" not in _cache:
        try: _cache["h"] = joblib.load(_path("header.joblib"))
        except Exception:
            ex = [(t, r) for r, ts in seed.HEADERS.items() for t in ts]
            _cache["h"] = HeaderModel().fit(ex)
    return _cache["h"]


def content_model():
    if "c" not in _cache:
        try: _cache["c"] = joblib.load(_path("content.joblib"))
        except Exception: _cache["c"] = None
    return _cache["c"]
