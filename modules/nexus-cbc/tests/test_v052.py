import os, unittest
os.environ["NEXUS_CALENDAR_AUTOSYNC"] = "0"
from nexus_cbc import schedule, termcal, db, units
from nexus_cbc.learn import appendix

CIRCULAR_2027 = """TERM  OPENING DATE  CLOSING DATE
Term I 4th January 2027 1st April 2027
Half term 24th February 2027 28th February 2027
Term II 26th April 2027 30th July 2027
Half term 23rd June 2027 27th June 2027
Term III 23rd August 2027 22nd October 2027"""


class Shares(unittest.TestCase):
    def test_proportional_and_exact(self):
        sh = schedule.shares(150, [60, 65, 45]); self.assertEqual(sum(sh), 150)
        self.assertLessEqual(max(a / b for a, b in zip(sh, [60, 65, 45])) - min(a / b for a, b in zip(sh, [60, 65, 45])), 0.03)

    def test_never_over_capacity_and_short_year(self):
        self.assertEqual(schedule.shares(500, [60, 65, 45]), [60, 65, 45]); self.assertEqual(schedule.shares(10, [0, 0, 0]), [0, 0, 0])


class Calendar(unittest.TestCase):
    def setUp(self):
        import tempfile; self.con = db.connect(os.path.join(tempfile.mkdtemp(), "c.sqlite"))

    def test_seed_and_projection(self):
        c = termcal.effective(self.con, "S", 2026, refresh=False)
        self.assertEqual([c[t]["weeks"] for t in (1, 2, 3)], [13, 14, 9]); self.assertEqual(c[1]["half_term_week"], 8)
        p = termcal.effective(self.con, "S", 2027, refresh=False)
        self.assertEqual(p[1]["origin"], "projection"); self.assertEqual([p[t]["weeks"] for t in (1, 2, 3)], [13, 14, 9])

    def test_pasted_circular_replaces_projection(self):
        r = termcal.sync(self.con, texts={"circular": CIRCULAR_2027}); self.assertEqual([f["year"] for f in r["found"]], [2027])
        c = termcal.effective(self.con, "S", 2027, refresh=False); self.assertEqual(c[1]["origin"], "manual"); self.assertEqual(c[1]["opens"], "2027-01-04"); self.assertEqual(c[3]["weeks"], 9)


class Resources(unittest.TestCase):
    def test_clean_drops_web_addresses(self):
        self.assertNotIn("www", appendix.clean("Good News Bible Digital Resources @ www.kec.ac.ke Posters"))

    def test_never_blank(self):
        out = units.resources_for({"resources": "", "area_resources": None, "exps": [], "name": "x"}, {"exp_idx": [], "title": "t"})
        self.assertTrue(out)

    def test_bullets_split(self):
        out = units.resources_for({"resources": "• Good News Bible • Charts", "area_resources": None, "exps": [], "name": "x"}, {"exp_idx": [], "title": "t"})
        j = " | ".join(out); self.assertIn("Good News Bible", j); self.assertIn("Charts", j)


if __name__ == "__main__": unittest.main()
