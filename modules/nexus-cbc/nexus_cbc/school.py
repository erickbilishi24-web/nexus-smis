"""School data adapter. NEXUS SMIS integration point: implement SchoolData against the real NEXUS database.
Nothing here invents data - missing values stay blank so the teacher completes them.
"""
import json
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class SchoolContext:
    school_id: str
    school_name: str = ""
    logo_path: Optional[str] = None
    teacher_name: str = ""
    teacher_id: str = ""
    class_name: str = ""            # e.g. "7 Blue"
    roll: Optional[int] = None
    venue: str = ""
    lessons_per_week: int = 5
    year: int = 0
    term_teaching_weeks: dict = field(default_factory=dict)   # {1: [1,2,...], 2: [...]} week numbers that are teaching weeks
    lesson_time: str = ""           # "8:40 - 9:20"
    learners: List[dict] = field(default_factory=list)        # [{"adm":"1234","name":"..."}]

    @staticmethod
    def from_json(path):
        d = json.load(open(path))
        d["term_teaching_weeks"] = {int(k): v for k, v in d.get("term_teaching_weeks", {}).items()}
        return SchoolContext(**d)

    def weeks(self, term):
        return self.term_teaching_weeks.get(int(term)) or list(range(1, 12))   # default: 11 teaching weeks


class SchoolData:
    """Protocol - override in the NEXUS integration."""
    def context(self, school_id, teacher_id, year, term, grade, learning_area, class_name=None) -> SchoolContext:
        raise NotImplementedError


class StaticSchoolData(SchoolData):
    def __init__(self, ctx: SchoolContext): self.ctx = ctx
    def context(self, *a, **k): return self.ctx
