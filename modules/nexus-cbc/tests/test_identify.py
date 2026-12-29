"""Cover-based identification: the design's own words decide grade / learning area / edition, not its file name."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nexus_cbc import identify as I
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class T(unittest.TestCase):
    def test_mislabelled_file_name(self):          # 'Grade 1 Curriculum Designs - Kenya Institute...' is really Indigenous Languages
        x = I.identify("REPUBLIC OF KENYA EARLY YEARS CURRICULUM DESIGN SUBJECT INDIGENOUS LANGUAGES GRADE 1 KENYA INSTITUTE OF CURRICULUM DEVELOPMENT JULY 2021", "070 Grade 1 Curriculum Designs - Kenya Institute of Curriculum Development.pdf")
        self.assertEqual((x["grade"], x["learning_area"], x["edition"]), ("1", "Indigenous Languages", 2021))

    def test_file_says_phe_cover_says_pe_and_sports(self):
        x = I.identify("JUNIOR SECONDARY SCHOOL CURRICULUM DESIGN PHYSICAL EDUCATION AND SPORTS GRADE 8 First Published in 2022", "118 GRADE 8 PHE.pdf")
        self.assertEqual((x["grade"], x["learning_area"]), ("8", "Physical Education"))

    def test_longest_specific_area_wins(self):
        self.assertEqual(I.identify("JUNIOR SCHOOL CURRICULUM DESIGN CREATIVE ARTS AND SPORTS GRADE 9 FIRST PUBLISHED 2024")["learning_area"], "Creative Arts and Sports")
        self.assertEqual(I.identify("UPPER PRIMARY SCHOOL CURRICULUM DESIGN CREATIVE ARTS GRADE 6 FIRST PUBLISHED 2024")["learning_area"], "Creative Arts")

    def test_kiswahili_and_early_years_names(self):
        x = I.identify("MTAALA WA DARAJA LA AWALI KISWAHILI ACTIVITIES GREDI YA 3 TAASISI YA UKUZAJI MITAALA KENYA 2022")
        self.assertEqual((x["grade"], x["learning_area"]), ("3", "Kiswahili Activities"))
        self.assertEqual(I.identify("KISWAHILI GREDI YA SABA TOLEO LA KWANZA 2022 ILIYOREKEBISHWA 2024")["grade"], "7")

    def test_edition_is_the_newest_published_year(self):
        self.assertEqual(I.identify("MATHEMATICS GRADE 7 FIRST PUBLISHED 2022 REVISED 2024 ALL RIGHTS RESERVED")["edition"], 2024)
        self.assertEqual(I.identify("GRADE 7 MATHEMATICS KENYA INSTITUTE OF CURRICULUM DEVELOPMENT 2021")["edition"], 2021)

    def test_combined_volume_and_prepri(self):
        x = I.identify("UPPER PRIMARY LEVEL DESIGNS LEARNING AREA: ENGLISH GRADE 5 NOVEMBER 2019 GRADE 5 & 6 VOLUME FOUR")
        self.assertEqual(x["grade"], "5"); self.assertEqual(x["combined_grades"], ["5", "6"])
        self.assertEqual(I.identify("PRE PRIMARY ONE CURRICULUM DESIGNS 2017")["grade"], "PP1")

    def test_unknown_cover_falls_back_to_none(self):
        self.assertIsNone(I.identify("SOME UNRELATED TEXT", "zzz.pdf")["learning_area"])

    def test_real_grade7_mathematics(self):
        p = os.path.join(ROOT, "data/in/GRADE.7.MATHEMATICS.pdf")
        if not os.path.exists(p): self.skipTest("data/in/GRADE.7.MATHEMATICS.pdf not present")
        x = I.identify(I.cover_text(p), "anything-at-all.pdf")
        self.assertEqual((x["grade"], x["learning_area"], x["edition"]), ("7", "Mathematics", 2024))


if __name__ == "__main__":
    unittest.main()
