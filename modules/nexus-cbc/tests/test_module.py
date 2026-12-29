import os, sys, json, shutil, tempfile, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from docx import Document
from nexus_cbc import db, ingest, curriculum, units, service, school as S, content as K, config
from tests.make_fixture import make

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDF7 = os.path.join(ROOT, "data/in/GRADE.7.MATHEMATICS.pdf")
REVIEWED = os.path.join(ROOT, "data/reviewed")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.fix = make(cls.tmp)
        z = os.path.join(cls.tmp, "all.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.write(PDF7, "G7/GRADE.7.MATHEMATICS.pdf"); zf.write(PDF7, "dup/Copy.pdf"); zf.write(cls.fix, "G5/GRADE 5 TEST SCIENCE.pdf")
            zf.writestr("readme.txt", "x"); zf.writestr("bad/G9.pdf", b"%PDF-1.4 junk"); zf.writestr("../evil.txt", "zip-slip")
        cls.con = db.connect(os.path.join(cls.tmp, "t.sqlite"))
        cls.report = ingest.ingest(z, cls.con, report_dir=cls.tmp)
        cls.d7 = curriculum.find_document(cls.con, 7, "Mathematics")
        cls.d5 = curriculum.find_document(cls.con, 5, "Test Science")
        cls.rep7 = service.generate_units(cls.con, cls.d7["id"], units.ReviewedFileProvider(REVIEWED), fallback=units.HeuristicProvider())
        cls.rep5 = service.generate_units(cls.con, cls.d5["id"], units.HeuristicProvider())
        cls.sc = S.SchoolContext(school_id="A", school_name="School A", teacher_name="Teacher One", teacher_id="T1", class_name="7 Blue", roll=40, year=2027)
        cls.t1 = service.User("T1", "A", "teacher", "Teacher One")
        cls.scheme = service.generate_scheme(cls.con, cls.t1, cls.sc, 7, "Mathematics", 1)


class TestIngestion(Base):
    def test_zip_processed_and_problems_reported(self):
        t = self.report["totals"]
        self.assertEqual(t["documents_ingested"], 2)
        issues = " ".join(" ".join(x["issues"]) for x in self.report["skipped"])
        self.assertIn("identical_to", issues); self.assertIn("parse_error", issues); self.assertIn("unsupported_type", issues)
        self.assertTrue(any(p["issue"] == "unsafe_path_skipped" for p in self.report["extraction_problems"]))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.tmp), "evil.txt")))

    def test_grade7_structure_exact(self):
        c = self.con
        self.assertEqual(c.execute("SELECT COUNT(*) FROM sub_strand WHERE doc_id=?", (self.d7["id"],)).fetchone()[0], 18)
        self.assertEqual(c.execute("SELECT SUM(suggested_lessons) FROM sub_strand WHERE doc_id=?", (self.d7["id"],)).fetchone()[0], 150)
        self.assertEqual(self.d7["curriculum_version"], "2022 / Rev. 2024")

    def test_other_grade_and_area_detected_without_hardcoding(self):
        self.assertEqual((self.d5["grade"], self.d5["learning_area"]), ("5", "Test Science"))
        subs = curriculum.sub_strands(self.con, self.d5["id"])
        self.assertEqual([s["lessons"] for s in subs], [3, 4])
        self.assertEqual(len(subs[0]["kiqs"]), 1); self.assertEqual(len(subs[1]["kiqs"]), 2)

    def test_original_wording_and_page_traceability(self):
        c = curriculum.context(self.con, self.con.execute("SELECT id FROM sub_strand WHERE doc_id=? AND code='1.2'", (self.d7["id"],)).fetchone()[0])
        self.assertEqual((c["pdf_page_start"], c["printed_page_start"]), (11, "3"))
        self.assertTrue(c["slos"][0]["raw_text"].startswith("test divisibility"))

    def test_symbol_repair_keeps_raw(self):
        r = self.con.execute("SELECT text,raw_text FROM slo s JOIN sub_strand ss ON ss.id=s.sub_strand_id WHERE ss.doc_id=? AND ss.code='4.2' AND letter='c'", (self.d7["id"],)).fetchone()
        self.assertIn("90°", r["text"]); self.assertIn("900", r["raw_text"])


class TestUnits(Base):
    def test_exact_lesson_counts_all_substrands(self):
        for doc in (self.d7, self.d5):
            for ctx in curriculum.sub_strands(self.con, doc["id"]):
                self.assertEqual(len(curriculum.units(self.con, ctx["id"])), ctx["lessons"], ctx["name"])

    def test_coverage_all_pass(self):
        for r in self.rep7 + self.rep5:
            self.assertEqual(r["validation"], "PASS", r)
            self.assertEqual(r["slo_missing"], []); self.assertEqual(r["experience_missing"], [])

    def test_heuristic_also_exact_for_every_grade7_substrand(self):
        for ctx in curriculum.sub_strands(self.con, self.d7["id"]):
            us = units.HeuristicProvider().generate(ctx)
            self.assertEqual(units.validate_units(ctx, us), [], ctx["name"])

    def test_validator_rejects_bad_sets(self):
        ctx = curriculum.sub_strands(self.con, self.d7["id"])[1]
        us = units.ReviewedFileProvider(REVIEWED).generate(ctx)
        self.assertTrue(units.validate_units(ctx, us[:-1]))
        import copy
        b = copy.deepcopy(us); b[1]["title"] = b[0]["title"]; self.assertTrue(units.validate_units(ctx, b))
        b = copy.deepcopy(us); [u.update(exp_idx=[]) for u in b]; self.assertTrue(units.validate_units(ctx, b))
        with self.assertRaises(ValueError): units.store(self.con, ctx, us[:-1], "x", 0.1, replace=True)

    def test_units_generated_once_and_reused(self):
        ctx = curriculum.sub_strands(self.con, self.d7["id"])[1]
        before = [u["id"] for u in curriculum.units(self.con, ctx["id"])]
        service.generate_units(self.con, self.d7["id"], units.HeuristicProvider())   # no replace -> untouched
        self.assertEqual(before, [u["id"] for u in curriculum.units(self.con, ctx["id"])])

    def test_llm_provider_retries_then_succeeds(self):
        ctx = curriculum.sub_strands(self.con, self.d7["id"])[1]
        good = units.ReviewedFileProvider(REVIEWED).generate(ctx)
        calls = []
        def transport(system, user):
            calls.append(user); return "no json at all" if len(calls) == 1 else (json.dumps(good[:-1]) if len(calls) == 2 else json.dumps(good))
        out = units.LLMProvider(transport).generate(ctx)
        self.assertEqual(len(out), 7); self.assertEqual(len(calls), 3); self.assertIn("rejected", calls[2])

    def test_llm_failure_falls_back_and_is_flagged(self):
        ctx_doc = self.d5["id"]
        con = db.connect(os.path.join(self.tmp, "fb.sqlite")); ingest.ingest(self.fix, con, report_dir=self.tmp)
        d = curriculum.find_document(con, 5, "Test Science")
        rep = service.generate_units(con, d["id"], units.LLMProvider(lambda s, u: "garbage"), fallback=units.HeuristicProvider())
        self.assertTrue(all("fallback" in r["generator"] for r in rep))


class TestScheme(Base):
    def setUp(self): self.doc = service.get_document(self.con, self.t1, self.scheme)

    def test_ten_columns_in_configured_order(self):
        for layout, cols in config.SCHEME_LAYOUTS.items():
            self.assertEqual(len(cols), 10)
            p = service.export(self.con, self.t1, self.scheme, self.tmp, "docx", layout)
            t = Document(p).tables[0]
            self.assertEqual(len(t.columns), 10)
            self.assertEqual([c.text.replace("\n", " ") for c in t.rows[0].cells], [h.replace("\n", " ") for _, h in cols])

    def test_rows_equal_units_in_sequence_and_no_contamination(self):
        rows = self.doc["content"]["rows"]
        self.assertEqual(len(rows), 55)           # 11 teaching weeks x 5
        titles = [r["_unit_title"] for r in rows]
        self.assertEqual(len(set((r["_unit_id"]) for r in rows)), 55)
        for r in rows:
            u = self.con.execute("SELECT t.title, s.name, st.name AS strand FROM teachable_unit t JOIN sub_strand s ON s.id=t.sub_strand_id JOIN strand st ON st.id=s.strand_id WHERE t.id=?", (r["_unit_id"],)).fetchone()
            self.assertEqual((r["substrand"], r["strand"], r["_unit_title"]), (u["name"], u["strand"], u["title"]))

    def test_reflection_blank_and_fields_clean(self):
        for r in self.doc["content"]["rows"]:
            self.assertEqual(r["refl"], "")
            blob = " ".join(str(r[k]) for k in ("strand", "substrand", "outcome", "experience", "kiq", "resources"))
            self.assertNotRegex(blob, r"Property of the Government|Not for Sale|https?://|Page \|")
            self.assertNotRegex(r["outcome"], r"(?i)by the end of the sub")
            self.assertEqual(r["outcome"].count("\n"), 3)        # lead-in + a, b, c
            self.assertNotRegex(r["strand"] + r["substrand"], r"\d\.\d")

    def test_week_and_lesson_numbering(self):
        rows = self.doc["content"]["rows"]
        self.assertEqual([r["lsn"] for r in rows[:6]], ["1", "2", "3", "4", "5", "1"])
        self.assertEqual((rows[0]["wk"], rows[5]["wk"], rows[1]["wk"]), ("1", "2", ""))

    def test_kiq_only_official(self):
        official = {r["text"] for r in self.con.execute("SELECT text FROM kiq")}
        for r in self.doc["content"]["rows"]:
            for q in r["kiq"].split("\n"): self.assertIn(q, official)

    def test_status_is_draft(self):
        self.assertEqual(self.doc["status"], service.DRAFT)


class TestLessonPlan(Base):
    def test_plan_matches_selected_unit_and_layout(self):
        sch = service.get_document(self.con, self.t1, self.scheme)
        idx = 4
        lp = service.get_document(self.con, self.t1, service.generate_lesson_plan(self.con, self.t1, self.sc, self.scheme, idx))
        row = sch["content"]["rows"][idx]; m = lp["content"]["meta"]; L = lp["content"]["lesson"]
        self.assertEqual(lp["unit_id"], row["_unit_id"]); self.assertEqual(L["title"], row["_unit_title"])
        self.assertEqual((m["strand"], m["substrand"]), (row["strand"], row["substrand"]))
        self.assertEqual(len(L["outcomes"]), 3); self.assertEqual(len(L["steps"]), 4)
        self.assertEqual([s[0] for s in L["steps"]], ["STEP 1 – START AND SHOW", "STEP 2 – TRY IT TOGETHER", "STEP 3 – HAVE A GO", "STEP 4 – SHARE AND IMPROVE"])
        official = {r["text"] for r in self.con.execute("SELECT text FROM kiq")}
        for q in L["kiq"]: self.assertIn(q, official)
        p = service.export(self.con, self.t1, lp["id"], self.tmp, "docx", layout="spec")
        d = Document(p); text = "\n".join(x.text for x in d.paragraphs)
        self.assertIn("By the end of the lesson, the learner should be able to:", text)
        self.assertIn("REFLECTION ON THE LESSON:", text)
        refl_tbl = d.tables[-1]; self.assertEqual(refl_tbl.rows[0].cells[0].text.strip(), "")     # blank, editable
        self.assertNotIn("Learners understood", text); self.assertEqual(len(d.tables), 3)
        # default = the client's sample layout: one header table, plain STEP 1..4, sub-strand with lesson topic in brackets, no numbering
        d2 = Document(service.export(self.con, self.t1, lp["id"], self.tmp, "docx")); t2 = "\n".join(x.text for x in d2.paragraphs)
        self.assertEqual(len(d2.tables), 2); self.assertEqual([c.text for c in d2.tables[0].rows[0].cells], ["SCHOOL", "GRADE", "LEARNING AREA", "DATE", "TIME", "ROLL"])
        heads = [x.text.strip() for x in d2.paragraphs if x.text.strip()]
        for h in ("STRAND:", "SUB STRAND:", "SPECIFIC LEARNING OUTCOMES:", "KEY INQUIRY QUESTION (S)", "LEARNING RESOURCES", "ORGANISATION OF LEARNING", "INTRODUCTION", "LESSON DEVELOPMENT", "STEP 1", "STEP 2", "STEP 3", "STEP 4", "CONCLUSION:", "EXTENDED ACTIVITIES:", "REFLECTION ON THE LESSON:"):
            self.assertTrue(any(x.startswith(h) for x in heads), h)
        order = [next(i for i, x in enumerate(heads) if x.startswith(h)) for h in ("STRAND:", "SUB STRAND:", "SPECIFIC", "KEY INQ", "LEARNING RES", "ORGANISATION", "INTRODUCTION", "LESSON DEV", "STEP 1", "STEP 4", "CONCLUSION", "EXTENDED", "REFLECTION")]
        self.assertEqual(order, sorted(order)); self.assertNotIn("LESSON TITLE", t2); self.assertIn("(" + row["_unit_title"] + ")", t2)
        for lab in ("a) ", "b) ", "c) "): self.assertTrue(any(x.startswith(lab) for x in heads), lab)      # three outcomes always labelled a, b, c

    def test_strand_on_every_scheme_row_and_outcomes_abc(self):
        sch = service.get_document(self.con, self.t1, self.scheme)
        d = Document(service.export(self.con, self.t1, self.scheme, self.tmp, "docx")); rows = d.tables[0].rows[1:]
        self.assertEqual(len(rows), len(sch["content"]["rows"]))
        for r, src in zip(rows, sch["content"]["rows"]):
            self.assertEqual(r.cells[2].text.strip(), src["strand"]); self.assertTrue(r.cells[2].text.strip())
            o = r.cells[4].text.splitlines(); self.assertEqual([x[:3] for x in o[-3:]], ["a) ", "b) ", "c) "])

    def test_each_lesson_differs_and_follows_sequence(self):
        a = service.get_document(self.con, self.t1, service.generate_lesson_plan(self.con, self.t1, self.sc, self.scheme, 5))["content"]["lesson"]
        b = service.get_document(self.con, self.t1, service.generate_lesson_plan(self.con, self.t1, self.sc, self.scheme, 6))["content"]["lesson"]
        self.assertNotEqual(a["title"], b["title"]); self.assertIn(a["title"].lower()[:20], " ".join(b["steps"][0][1]).lower())

    def test_llm_lesson_with_wrong_kiq_or_reflection_rejected(self):
        class Bad:
            def lesson(self, ctx, unit, p, n, links):
                c = K.heuristic_lesson(ctx, unit, p, n, links); c["kiq"] = ["Invented question?"]; return c
        with self.assertRaises(ValueError): service.generate_lesson_plan(self.con, self.t1, self.sc, self.scheme, 3, llm=Bad())

    def test_other_documents(self):
        n = service.generate_notes(self.con, self.t1, self.sc, self.scheme, 2); a = service.generate_assessment(self.con, self.t1, self.sc, self.scheme, 2)
        r = service.generate_records(self.con, self.t1, self.sc, self.scheme); pr = service.generate_progress(self.con, self.t1, self.sc, self.scheme, 2)
        for i in (n, a, r, pr): self.assertTrue(os.path.exists(service.export(self.con, self.t1, i, self.tmp, "docx")))
        rec = service.get_document(self.con, self.t1, r)["content"]["rows"]
        self.assertEqual(len(rec), 55)                       # never auto-marked as taught: no date/remarks fields filled
        self.assertNotIn("taught", json.dumps(rec).lower())
        notes = service.get_document(self.con, self.t1, n)["content"]["notes"]
        self.assertEqual(notes["generator"], "outline")


class TestWorkflowAndSecurity(Base):
    def test_no_auto_approve_edit_history_export(self):
        d = service.get_document(self.con, self.t1, self.scheme)
        self.assertTrue(d["status"].startswith("DRAFT")); self.assertIsNone(d["approved_by"])
        c = d["content"]; c["rows"][0]["refl"] = "Taught well"
        v = service.edit_document(self.con, self.t1, self.scheme, c, "teacher edit"); self.assertEqual(v, 2)
        label = service.approve_document(self.con, self.t1, self.scheme); self.assertTrue(label.startswith("APPROVED"))
        with self.assertRaises(service.PermissionDenied): service.edit_document(self.con, self.t1, self.scheme, c)
        acts = [h["action"] for h in service.history(self.con, self.t1, self.scheme)]
        self.assertEqual(acts, ["generated", "teacher edit", "approved"])
        pdf = service.export(self.con, self.t1, self.scheme, self.tmp, "pdf"); self.assertTrue(os.path.getsize(pdf) > 5000)

    def test_school_and_teacher_isolation(self):
        other_school = service.User("T9", "B", "teacher"); other_teacher = service.User("T2", "A", "teacher"); admin = service.User("AD", "A", "admin"); admin_b = service.User("AB", "B", "admin")
        did = service.generate_notes(self.con, self.t1, self.sc, self.scheme, 1)
        for u in (other_school, other_teacher, admin_b):
            with self.assertRaises(service.PermissionDenied): service.get_document(self.con, u, did)
        self.assertEqual(service.get_document(self.con, admin, did)["id"], did)
        self.assertEqual(service.list_documents(self.con, other_school), [])

    def test_unit_approval_recorded(self):
        ctx = curriculum.sub_strands(self.con, self.d5["id"])[0]
        units.approve_units(self.con, ctx["id"], "reviewer1")
        us = curriculum.units(self.con, ctx["id"], "APPROVED"); self.assertEqual(len(us), ctx["lessons"]); self.assertEqual(us[0]["approved_by"], "reviewer1")


class TestSecondCurriculum(Base):
    def test_full_chain_on_other_grade_and_area(self):
        sc = S.SchoolContext(school_id="A", school_name="School A", teacher_name="T", year=2027, lessons_per_week=2, term_teaching_weeks={1: [1, 2, 3]})
        did = service.generate_scheme(self.con, self.t1, sc, 5, "Test Science", 1)
        rows = service.get_document(self.con, self.t1, did)["content"]["rows"]
        self.assertEqual(len(rows), 6); self.assertEqual({r["substrand"] for r in rows}, {"Plants", "Animals"})
        self.assertTrue(all(r["strand"] == "Living Things" for r in rows))
        lp = service.generate_lesson_plan(self.con, self.t1, sc, did, 4)
        self.assertEqual(service.get_document(self.con, self.t1, lp)["content"]["meta"]["learning_area"], "Test Science")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestMissingLessonCounts(Base):
    """Designs that state no lesson count (Senior School, some languages): never guessed; a person sets it, and it is recorded."""
    def test_set_and_distribute(self):
        d = self.d5["id"]; subs = curriculum.sub_strands(self.con, d); a, b = subs[0]["id"], subs[1]["id"]
        self.con.execute("UPDATE sub_strand SET suggested_lessons=NULL WHERE id IN (?,?)", (a, b)); self.con.commit()
        rep = service.generate_units(self.con, d, units.HeuristicProvider(), replace=True)
        bad = [r for r in rep if not r["stored"]]; self.assertEqual(len(bad), 2); self.assertIn("never guessed", bad[0]["problems"][0])
        self.assertEqual(service.set_lessons(self.con, a, 5, "admin1"), 5)
        got = service.distribute_lessons(self.con, d, sum(c["lessons"] or 0 for c in curriculum.sub_strands(self.con, d)) + 11, "admin1")
        self.assertEqual(list(got), [b]); self.assertEqual(got[b], 11)
        self.assertGreaterEqual(self.con.execute("SELECT COUNT(*) FROM review_flag WHERE code='lessons_set_by_user'").fetchone()[0], 2)
        with self.assertRaises(ValueError): service.set_lessons(self.con, a, 0)
        rep = service.generate_units(self.con, d, units.HeuristicProvider(), replace=True)
        self.assertTrue(all(r["stored"] for r in rep if r["code"] in (subs[0]["code"], subs[1]["code"])))
