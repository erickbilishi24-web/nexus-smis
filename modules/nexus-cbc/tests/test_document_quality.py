import unittest

from nexus_cbc import units
from nexus_cbc.render.scheme import scheme_rows
from nexus_cbc.service import _repair_generated_content, validate_lesson


class DocumentQualityTest(unittest.TestCase):
    def test_missing_fields_get_specific_agriculture_content(self):
        ctx = {
            "name": "Crop Production",
            "resources": "",
            "area_resources": None,
            "exps": [{"idx": 1, "text": "Learners collect soil samples and compare their texture."}],
        }
        unit = {"title": "Inorganic fertilisers and soil nutrients", "focus": "Inorganic fertilisers", "exp_idx": [1]}
        question = units.inquiry_for(unit, ctx)
        resources = units.resources_for(ctx, unit)
        self.assertIn("fertilisers", question.lower())
        self.assertGreaterEqual(len(resources), 3)
        self.assertTrue(any("soil" in item.lower() for item in resources))

    def test_revision_rows_are_topic_and_activity_varied(self):
        rows = [
            {"filler": True, "wk": wk, "lsn": lesson, "first_of_week": lesson == 1, "last_slot": False}
            for wk, lesson in ((1, 1), (1, 2), (2, 1), (2, 2))
        ]
        result = scheme_rows(rows, covered=["Inorganic fertilisers", "Water conservation", "Vegetative propagation", "Agroforestry"])
        self.assertTrue(all(row["kiq"] and row["resources"] for row in result))
        self.assertGreater(len({row["experience"] for row in result}), 1)
        self.assertGreater(len({row["outcome"] for row in result}), 1)
        self.assertTrue(all(row["substrand"] != "Revision and consolidation" for row in result))
        self.assertTrue(any(row["substrand"].startswith("Applied practice:") for row in result))

    def test_outcome_category_labels_are_not_shown_in_scheme_cells(self):
        rows = [{
            "ctx": {"id": 1, "name": "Linear functions", "strand_name": "Algebra"},
            "unit": {"id": 9, "title": "Function models", "detail": {
                "focus": "Function models", "stage": "", "resources": ["graph paper"],
                "outcomes": {
                    "knowledge": "Knowledge: Identify key features of linear and quadratic functions",
                    "skill": "Skill: Construct and interpret a function model from given data",
                    "attitude": "Attitude: Value checking whether a model fits its context",
                }, "assessment_kind": "written"
            }},
            "links": {"exp": [{"idx": 1, "text": "Learners construct graphs."}], "kiq": [{"text": "How does the graph fit the data?"}]},
            "wk": 1, "lsn": 1, "first_of_week": True,
        }]
        result = scheme_rows(rows)
        self.assertNotIn("Knowledge:", result[0]["outcome"])
        self.assertNotIn("Skill:", result[0]["outcome"])
        self.assertNotIn("Attitude:", result[0]["outcome"])
        self.assertIn("Identify key features", result[0]["outcome"])

    def test_saved_legacy_warning_is_repaired_on_load(self):
        content = {"kind": "scheme", "rows": [{"kiq": "[REVIEW: no official inquiry question available]", "_unit_title": "Formal Presentations", "substrand": "Formal Presentations", "strand": "Oral Communication"}]}
        repaired = _repair_generated_content(content)
        self.assertNotIn("[REVIEW:", repaired["rows"][0]["kiq"])
        self.assertIn("formal presentations", repaired["rows"][0]["kiq"].lower())

    def test_provisional_generated_inquiry_question_is_accepted(self):
        unit = {"title": "Torque and rotational equilibrium"}
        lesson = {"title": unit["title"], "outcomes": ["a", "b", "c"],
                  "steps": [("STEP 1", []), ("STEP 2", []), ("STEP 3", []), ("STEP 4", [])],
                  "kiq": ["How does torque affect balance?"], "resources": ["metre rule"]}
        self.assertEqual(validate_lesson({}, unit, lesson, {"kiq": []}), [])


if __name__ == "__main__":
    unittest.main()
