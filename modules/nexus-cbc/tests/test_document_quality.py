import unittest

from nexus_cbc import units
from nexus_cbc.render.scheme import scheme_rows
from nexus_cbc.service import _repair_generated_content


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

    def test_saved_legacy_warning_is_repaired_on_load(self):
        content = {"kind": "scheme", "rows": [{"kiq": "[REVIEW: no official inquiry question available]", "_unit_title": "Formal Presentations", "substrand": "Formal Presentations", "strand": "Oral Communication"}]}
        repaired = _repair_generated_content(content)
        self.assertNotIn("[REVIEW:", repaired["rows"][0]["kiq"])
        self.assertIn("formal presentations", repaired["rows"][0]["kiq"].lower())


if __name__ == "__main__":
    unittest.main()
