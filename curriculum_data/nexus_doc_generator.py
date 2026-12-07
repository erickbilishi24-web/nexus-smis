"""
nexus_doc_generator.py
Deterministic KICD Curriculum Retriever + Scheme of Work & Lesson Plan Builder
for NEXUS SMIS.
"""
import sqlite3
import json
from pathlib import Path

class NexusCurriculumEngine:
    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        if not self.db_path.exists():
            raise FileNotFoundError(f"Curriculum database not found: {self.db_path}")

    def _connect(self):
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def list_available_subjects(self, grade: str):
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT learning_area, curriculum_version, COUNT(*) AS sub_strands,
                       SUM(COALESCE(lesson_count, 1)) AS total_lessons
                FROM structured_curriculum
                WHERE grade = ? AND is_active = 1
                GROUP BY learning_area, curriculum_version
                ORDER BY learning_area
            """, (grade,)).fetchall()
            return [dict(r) for r in rows]

    def retrieve_curriculum_units(self, grade: str, learning_area: str, strand_code: str = None):
        with self._connect() as conn:
            sql = """
                SELECT id, grade, learning_area, curriculum_version,
                       strand_code, strand_title, sub_strand_code, sub_strand_title,
                       lesson_count, specific_learning_outcomes,
                       suggested_learning_experiences, key_inquiry_questions,
                       learning_resources, assessment_methods, assessment_rubric,
                       core_competencies, pcis, values_text,
                       source_file, start_pdf_page, end_pdf_page, validation_status
                FROM structured_curriculum
                WHERE grade = ? AND learning_area = ? AND is_active = 1
            """
            params = [grade, learning_area]
            if strand_code:
                sql += " AND strand_code = ?"
                params.append(strand_code)
            sql += " ORDER BY id ASC"
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def build_scheme_of_work_skeleton(
        self, grade: str, learning_area: str, term: int = 1,
        weeks: int = 12, lessons_per_week: int = 5
    ):
        """
        Deterministically allocates KICD sub-strands across WK and LSN slots
        using all 10 required TSC/KICD Scheme of Work columns.
        """
        units = self.retrieve_curriculum_units(grade, learning_area)
        if not units:
            return {
                "status": "NO_OFFICIAL_CURRICULUM",
                "message": f"No verified KICD curriculum records found for {grade} - {learning_area}. Generation blocked to prevent hallucination.",
                "rows": []
            }

        max_slots = weeks * lessons_per_week
        sow_rows = []
        current_slot = 0

        for u in units:
            n_lessons = int(u["lesson_count"] or 1)
            for lesson_idx in range(1, n_lessons + 1):
                if current_slot >= max_slots:
                    break
                wk = (current_slot // lessons_per_week) + 1
                lsn = (current_slot % lessons_per_week) + 1
                current_slot += 1

                sow_rows.append({
                    "WK": wk,
                    "LSN": lsn,
                    "Strand": f"{u['strand_code'] or ''} {u['strand_title'] or ''}".strip(),
                    "Sub-strand": f"{u['sub_strand_code'] or ''} {u['sub_strand_title'] or ''} (Lesson {lesson_idx}/{n_lessons})".strip(),
                    "Lesson Learning Outcome": u["specific_learning_outcomes"] or "[MISSING IN SOURCE - REVIEW REQUIRED]",
                    "Learning Experiences": u["suggested_learning_experiences"] or "",
                    "Key Inquiry Question": u["key_inquiry_questions"] or "",
                    "Learning Resources": u["learning_resources"] or "",
                    "Assessment": u["assessment_methods"] or "",
                    "Refl": "",
                    "_provenance": {
                        "source_file": u["source_file"],
                        "pdf_pages": f"{u['start_pdf_page']}-{u['end_pdf_page']}",
                        "curriculum_version": u["curriculum_version"],
                        "validation_status": u["validation_status"]
                    }
                })
            if current_slot >= max_slots:
                break

        return {
            "status": "SUCCESS",
            "metadata": {
                "grade": grade,
                "learning_area": learning_area,
                "term": term,
                "weeks": weeks,
                "lessons_per_week": lessons_per_week,
                "total_lessons_scheduled": len(sow_rows),
                "curriculum_version": units[0]["curriculum_version"]
            },
            "rows": sow_rows
        }

    def build_llm_refinement_prompt(self, sow_skeleton: dict):
        """
        Generates a strict grounded prompt for Gemini/OpenAI in NEXUS SMIS
        to split multi-lesson outcomes into single-lesson objectives without
        altering official KICD wording.
        """
        return f"""You are the NEXUS SMIS Kenyan CBC Curriculum Document Engine.
Refine the following pre-scheduled Scheme of Work JSON rows so each lesson (LSN) focuses on a progressive, single-lesson objective derived STRICTLY from the official KICD Specific Learning Outcomes provided.

STRICT RULES:
1. NEVER alter the Strand, Sub-strand, WK, or LSN values.
2. NEVER invent curriculum content not grounded in the provided KICD text.
3. Preserve official KICD verbs and terminology verbatim.
4. Keep "Refl" as an empty string "".
5. Return ONLY valid JSON matching the exact 10 columns:
   WK, LSN, Strand, Sub-strand, Lesson Learning Outcome, Learning Experiences, Key Inquiry Question, Learning Resources, Assessment, Refl.

INPUT SCHEME SKELETON:
{json.dumps(sow_skeleton, indent=2, ensure_ascii=False)}
"""
