import os
import tempfile
import unittest

os.environ["NEXUS_CALENDAR_AUTOSYNC"] = "0"

from nexus_cbc import allocation, curriculum, db


class Grade5EnglishAllocation(unittest.TestCase):
    def test_authorised_default_is_five_lessons_and_unknown_area_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = db.connect(os.path.join(tmp, "cbc.sqlite"))
            self.assertEqual(
                allocation.resolve(con, "school-a", "5", "English"),
                {"lessons_per_week": 5, "source": "config"},
            )
            with self.assertRaises(allocation.AllocationMissing):
                allocation.resolve(con, "school-a", "5", "Unknown Area")
            con.close()
        self.assertEqual(curriculum.display_label("Extensive reading 1.2.1 .1 Use of Reference Materials"), "Extensive reading Use of Reference Materials")
        self.assertEqual(curriculum.display_label("Word Classes 1.3.1.1Demonstrative Determiners"), "Word Classes Demonstrative Determiners")


if __name__ == "__main__":
    unittest.main()
