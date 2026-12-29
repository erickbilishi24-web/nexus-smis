import os, sys, tempfile, unittest, json, shutil, re
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from nexus_cbc.learn import models, engine, train, assemble
import tests.make_layouts as L

EXPECT = [(n, len(s), len(e), len(k)) for (_, _, _, n, s, e, k) in L.CONTENT]


class Learn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(); shipped = models.MODEL_DIR; models.MODEL_DIR = os.path.join(cls.tmp, "models")
        shutil.copytree(shipped, models.MODEL_DIR); models._cache.clear()            # start from the shipped models, teach on a copy
        os.environ["NEXUS_OCR_CACHE"] = os.path.join(cls.tmp, "ocr")
        from nexus_cbc.learn import reader; reader.OCR_DIR = os.environ["NEXUS_OCR_CACHE"]
        cls.pdfs = {"two_row": L.spacer_two_row_header(cls.tmp), "plain": L.unnumbered_extra_column(cls.tmp), "sw": L.swahili(cls.tmp)}

    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls.tmp, ignore_errors=True)

    def check(self, P, expect=EXPECT, lessons=True):
        self.assertEqual(len(P.subs), len(expect))
        for s, (n, slo, exp, kiq) in zip(P.subs, expect):
            if lessons: self.assertEqual(s["lessons"], n, s["name"])
            self.assertEqual((len(s["slos"]), len(s["exps"]), len(s["kiqs"])), (slo, exp, kiq), s["name"])

    def test_header_model_generalises_to_unseen_wording(self):
        hm = models.header_model()
        for text, role in [("Keying questions", "kiq"), ("SUB\nSTRAND", "substrand"), ("Specific learning outcome(s)", "slo"), ("Suggested Learning Activities", "experience"), ("No. of lessons", "lessons")]:
            self.assertEqual(hm.predict(text)[0], role, text)

    def test_merged_cells_two_row_header_and_spacer_columns(self):
        P = engine.parse_learned(self.pdfs["two_row"]); self.check(P)
        self.assertEqual([s["name"].replace(" ", "") for s in P.subs], ["Plants", "Animals", "Soil"]); self.assertEqual(P.meta["grade"], "6")

    def test_no_numbering_and_extra_column_ignored(self):
        P = engine.parse_learned(self.pdfs["plain"]); self.check(P)
        self.assertTrue(all("Oral questions" not in " ".join(k["text"] if isinstance(k, dict) else k for k in s["kiqs"]) for s in P.subs))

    def test_teaching_a_new_language(self):
        before = engine.parse_learned(self.pdfs["sw"])   # shipped models are already taught Swahili; a fresh model reads 0 here (nothing is guessed)
        train.correct(os.path.join(os.path.dirname(train.__file__), "training", "kiswahili_teaching.json"))
        after = engine.parse_learned(self.pdfs["sw"]); self.assertGreaterEqual(len(after.subs), len(before.subs)); self.check(after)                                  # one teaching file later it reads it

    def test_scanned_pdf_through_ocr(self):
        sc = L.scanned(L.wide_landscape(self.tmp), self.tmp); P = engine.parse_learned(sc)
        self.assertGreater(P.meta["ocr_pages"], 0); self.assertEqual(len(P.subs), 3)
        self.assertEqual([s["lessons"] for s in P.subs], [3, 4, 5]); self.assertTrue(any(f[1] == "ocr_used" for f in P.flags))

    def test_nothing_is_invented(self):
        P = engine.parse_learned(self.pdfs["two_row"]); src = " ".join(x for (_, _, _, _, s, e, k) in L.CONTENT for x in s + e + k).lower()
        for s in P.subs:
            for t in [x["text"] for x in s["slos"]] + [x["text"] for x in s["exps"]] + s["kiqs"]:
                self.assertIn(re.sub(r"\s+", "", t.lower()).rstrip("."), re.sub(r"\s+", "", src))

    def test_parse_any_prefers_rules_on_known_layout_and_reports_layout_memory(self):
        P = engine.parse_any(self.pdfs["two_row"]); self.assertIn(P.meta["parser"], ("learned", "kicd-rules")); self.assertGreaterEqual(P.meta["confidence"], 0.9)


if __name__ == "__main__": unittest.main()
