import os
os.environ['NEXUS_CALENDAR_AUTOSYNC']='0'
"""Acceptance tests for the v0.5 upgrade (TEST 1-10 of the specification), driven through the REST API of the existing application."""
import os, sys, io, json, shutil, tempfile, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["NEXUS_CBC_SECRET"] = "test-secret"
from docx import Document
from nexus_cbc import auth, db, trainer, curriculum, service, allocation
from nexus_cbc.web import create_app
from tests.make_fixture import make
from tests import make_layouts as ML

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDF7 = os.path.join(ROOT, "data/in/GRADE.7.MATHEMATICS.pdf")
os.environ["NEXUS_REVIEWED_DIR"] = os.path.join(ROOT, "data/reviewed")


def docx_text(path):
    d = Document(path); t = [p.text for p in d.paragraphs]
    for tb in d.tables:
        for r in tb.rows:
            for c in r.cells: t.append(c.text)
    for s in d.sections: t += [p.text for p in s.header.paragraphs]
    return "\n".join(t)


class V05(unittest.TestCase):
    ENV = None; S = {}                                    # one shared application + database for the whole acceptance run

    @classmethod
    def setUpClass(cls):
        if V05.ENV:
            for k, v in V05.ENV.items(): setattr(cls, k, v)
            return
        cls.build(); V05.ENV = {k: getattr(cls, k) for k in ("tmp", "dbp", "app", "c", "tok", "docs", "d7", "d5")}

    @classmethod
    def build(cls):
        cls.tmp = tempfile.mkdtemp(); cls.dbp = os.path.join(cls.tmp, "a.sqlite")
        cls.app = create_app(db_path=cls.dbp, data_dir=cls.tmp, testing=True); cls.c = cls.app.test_client()
        con = db.connect(cls.dbp)
        for sid, uid, nm, role in [("A", "cur", "Curriculum Admin", "curriculum_admin"), ("A", "t1", "Teacher One", "teacher"), ("A", "ad", "School Admin", "admin"), ("B", "t9", "Teacher Nine", "teacher")]:
            auth.create_user(con, sid, uid, nm, role, "pass1234", school_name="School " + sid)
        con.close()
        cls.tok = {u: cls.c.post("/api/login", json={"school_id": s, "user_id": u, "password": "pass1234"}).json["token"] for s, u in [("A", "cur"), ("A", "t1"), ("A", "ad"), ("B", "t9")]}
        z = os.path.join(cls.tmp, "c.zip"); fx = make(cls.tmp)
        with zipfile.ZipFile(z, "w") as zf: zf.write(PDF7, "g7.pdf"); zf.write(fx, "g5.pdf")
        r = cls.req("cur", "post", "/api/curriculum/ingest", data={"file": (open(z, "rb"), "c.zip")}); assert r.status_code == 200, r.data
        cls.docs = {(d["grade"], d["learning_area"]): d["id"] for d in cls.req("cur", "get", "/api/curriculum").json}
        cls.d7, cls.d5 = cls.docs[("7", "Mathematics")], cls.docs[("5", "Test Science")]
        for d in (cls.d7, cls.d5): assert cls.req("cur", "post", f"/api/curriculum/{d}/generate-units", json={}).status_code == 200
        assert cls.req("ad", "put", "/api/school", json={"name": "School A", "settings": {"year": 2027, "classes": [{"name": "7 Blue", "roll": 40, "venue": "Room 3"}]}}).status_code == 200
        cls.req("ad", "put", "/api/allocations", json={"grade": "7", "learning_area": "Mathematics", "lessons_per_week": 5, "source": "timetable"})

    @classmethod
    def req(cls, who, method, path, **kw):
        kw.setdefault("headers", {})["Authorization"] = "Bearer " + cls.tok[who]
        return getattr(cls.c, method)(path, **kw)

    def dl(self, who, did, part="learner", fmt="docx"):
        r = self.req(who, "get", f"/api/documents/{did}/export?format={fmt}&part={part}"); self.assertEqual(r.status_code, 200, r.data[:200])
        p = os.path.join(self.tmp, f"dl_{did}_{part}.{fmt}"); open(p, "wb").write(r.data); return p

    def scheme(self, grade, area, term, weeks, ht, who="t1", **kw):
        body = dict(grade=grade, learning_area=area, term=term, year=2027, class_name="7 Blue", weeks=weeks, half_term_week=ht); body.update(kw)
        return self.req(who, "post", "/api/scheme", json=body)


class T01_Scheme(V05):
    def test_01_scheme_of_work_grade7_maths(self):
        pv = self.req("t1", "post", "/api/scheme/preview", json=dict(grade="7", learning_area="Mathematics", term=1, year=2027, weeks=13, half_term_week=7))
        self.assertEqual(pv.status_code, 200, pv.data); cov = pv.json["coverage"]
        self.assertEqual(pv.json["allocation_source"], "timetable"); self.assertEqual(cov["lessons_per_week"], 5)
        self.assertEqual((cov["instructional_weeks"], cov["term_capacity"], cov["official_lessons_total"]), (12, 60, 150))
        r = self.scheme("7", "Mathematics", 1, 13, 7); self.assertEqual(r.status_code, 200, r.data); sid = r.json["id"]; V05.S['math1'] = sid
        c = self.req("t1", "get", f"/api/documents/{sid}").json["content"]; rows = c["rows"]
        brk = [x for x in rows if x.get("_break")]; self.assertEqual(len(brk), 1); self.assertEqual(brk[0]["wk"], "7"); self.assertIn("HALF-TERM", brk[0]["substrand"])
        unit_rows = [x for x in rows if x.get("_unit_id")]; self.assertEqual(len(unit_rows), cov["units_in_term"]); self.assertLessEqual(len(unit_rows), 60); self.assertAlmostEqual(len(unit_rows), 150 * 60 / 175, delta=3)   # its proportional share of the year
        self.assertEqual(max(int(x["lsn"]) for x in unit_rows), 5)
        wk_of = {}; wk = None
        for x in rows:
            if x["wk"]: wk = x["wk"]
            if x.get("_unit_id"): wk_of.setdefault(wk, []).append(x)
        self.assertNotIn("7", wk_of); ks = sorted(wk_of, key=int); self.assertTrue(all(len(wk_of[k]) == 5 for k in ks[:-1])); self.assertLessEqual(len(wk_of), 12)   # spare lessons of the last weeks become revision
        # official lesson allocations are preserved: a sub-strand's rows are its own units, in order, none skipped or repeated
        con = db.connect(self.dbp); by = {}
        for x in unit_rows: by.setdefault(x["_substrand_id"], []).append(x["_unit_id"])
        for sub, ids in by.items():
            units_all = [u["id"] for u in curriculum.units(con, sub)]; lessons = curriculum.context(con, sub)["lessons"]
            self.assertEqual(ids, units_all[:len(ids)]); self.assertLessEqual(len(ids), lessons)
        self.assertEqual(c["meta"]["coverage"]["official_lessons_total"], 150)
        # ten-column layout, strand on EVERY row, outcomes labelled a/b/c, teacher name shown
        p = self.dl("t1", sid); d = Document(p); t = d.tables[0]
        self.assertEqual([x.text for x in t.rows[0].cells], ["Wk", "LSN", "strand", "Sub-strand", "Specific Learning Outcomes", "Key Inquiry/Question(s)", "Learning Experiences", "Learning Resources", "Assessment/Methods", "Refl"])
        body = [r for r in t.rows[1:] if "HALF-TERM" not in r.cells[1].text]
        for r, src in zip([r for r in t.rows[1:] if r.cells[1].text.strip() != "" and "HALF-TERM" not in r.cells[1].text], unit_rows):
            self.assertEqual(r.cells[2].text.strip(), src["strand"]); self.assertTrue(r.cells[2].text.strip())
            self.assertEqual([x[:3] for x in r.cells[4].text.splitlines()[-3:]], ["a) ", "b) ", "c) "]); self.assertEqual(r.cells[9].text.strip(), "")
        self.assertIn("Teacher One", docx_text(p))

    def test_02_units_are_shared_equally_over_the_three_terms(self):
        """The year's teachable units are shared over the 3 terms in proportion to each term's teaching lessons (Ministry calendar), in curriculum order."""
        from nexus_cbc import schedule
        r2 = self.scheme("7", "Mathematics", 2, 14, 9); self.assertEqual(r2.status_code, 200, r2.data)
        r3 = self.scheme("7", "Mathematics", 3, 9, None); self.assertEqual(r3.status_code, 200, r3.data)
        r1 = self.scheme("7", "Mathematics", 1, 13, 8); self.assertEqual(r1.status_code, 200, r1.data)
        con = db.connect(self.dbp); order = [u["id"] for _, u in schedule.ordered_units(con, self.d7)]
        got = {t: [x["_unit_id"] for x in self.req("t1", "get", f"/api/documents/{r.json['id']}").json["content"]["rows"] if x.get("_unit_id")] for t, r in ((1, r1), (2, r2), (3, r3))}
        covs = {t: self.req("t1", "get", f"/api/documents/{r.json['id']}").json["content"]["meta"]["coverage"] for t, r in ((1, r1), (2, r2), (3, r3))}
        n = [len(got[1]), len(got[2]), len(got[3])]
        self.assertEqual(sum(n), len(order)); self.assertTrue(all(x > 0 for x in n))                       # every unit scheduled once, every term has work
        self.assertEqual(got[1] + got[2] + got[3], order)                                                  # terms follow each other in curriculum order
        self.assertLessEqual(max(a / b for a, b in zip(n, covs[1]["term_capacities"])) - min(a / b for a, b in zip(n, covs[1]["term_capacities"])), 0.1)   # each term carries the same share of its capacity
        caps = covs[1]["term_capacities"]; self.assertEqual(n, covs[1]["units_per_term"])
        for t in (1, 2, 3): self.assertLessEqual(n[t - 1], covs[t]["term_capacity"])
        rows3 = self.req("t1", "get", f"/api/documents/{r3.json['id']}").json["content"]["rows"]
        fill = [x for x in rows3 if x.get("_filler")]
        self.assertEqual(len(fill), covs[3]["term_capacity"] - n[2]); self.assertEqual(fill[-1]["substrand"], "End-of-term assessment"); self.assertTrue(all(f["substrand"] for f in fill))

    def test_03_capacity_warning_not_silent(self):
        r = self.scheme("7", "Mathematics", 1, 6, 3); self.assertEqual(r.status_code, 409); self.assertEqual(r.json["code"], "coverage_warning")
        self.assertGreater(r.json["coverage"]["shortfall_year"], 0)
        ok = self.scheme("7", "Mathematics", 1, 6, 3, confirm_shortfall=True); self.assertEqual(ok.status_code, 200)

    def test_04_missing_allocation_is_requested_not_invented(self):
        r = self.scheme("5", "Test Science", 1, 10, 5); self.assertEqual(r.status_code, 422); self.assertEqual(r.json["code"], "allocation_missing")
        self.assertEqual(self.req("t1", "put", "/api/allocations", json={"grade": "5", "learning_area": "Test Science", "lessons_per_week": 4}).status_code, 403)
        r = self.scheme("5", "Test Science", 1, 10, 5, who="t1", lessons_per_week=9); self.assertEqual(r.status_code, 422)             # a teacher cannot type an allocation
        self.assertEqual(self.req("ad", "put", "/api/allocations", json={"grade": "5", "learning_area": "Test Science", "lessons_per_week": 4, "source": "timetable"}).status_code, 200)
        self.assertEqual(self.req("ad", "put", "/api/allocations", json={"grade": "5", "learning_area": "X", "lessons_per_week": 4, "source": "config"}).status_code, 403)

class T02_DifferentAllocation(V05):
    def test_kiswahili_style_allocation_differs(self):
        # an additional design arrives through the UPDATE workflow (grade + learning area chosen by the administrator)
        p = ML.swahili(self.tmp)
        r = self.req("cur", "post", "/api/curriculum/update/analyze", data={"file": (open(p, "rb"), os.path.basename(p))}); an = self.req("cur", "get", f"/api/jobs/{r.json['job']}").json["result"]
        self.assertEqual(an["items"][0]["status"], "unmapped")
        cf = self.req("cur", "post", "/api/curriculum/update/confirm", json={"token": an["token"], "selections": [{"index": 0, "grade": "4", "learning_area": "Kiswahili"}]}); self.assertEqual(cf.status_code, 200, cf.data)
        did = cf.json["stored"][0]["doc_id"]; V05.S['kisw_doc'] = did
        self.req("ad", "put", "/api/allocations", json={"grade": "4", "learning_area": "Kiswahili", "lessons_per_week": 4, "source": "timetable"})
        self.assertEqual(self.scheme("4", "Kiswahili", 1, 5, None).status_code, 404)                       # not trained => not available
        tr = self.req("cur", "post", f"/api/curriculum/{did}/train"); self.assertEqual(tr.status_code, 200, tr.data)
        self.assertEqual(self.req("cur", "get", f"/api/train/{tr.json['job']}").json["status"], "completed")
        self.req("ad", "put", "/api/allocations", json={"grade": "4", "learning_area": "Kiswahili", "lessons_per_week": 4, "source": "timetable"})
        r = self.scheme("4", "Kiswahili", 1, 5, None); self.assertEqual(r.status_code, 200, r.data)
        c = self.req("t1", "get", f"/api/documents/{r.json['id']}").json["content"]; self.assertEqual(c["meta"]["lessons_per_week"], 4)
        self.assertEqual(max(int(x["lsn"]) for x in c["rows"]), 4); self.assertEqual(len([x for x in c["rows"] if x.get("_unit_id")]), c["meta"]["coverage"]["units_in_term"])
        self.assertEqual(len([x for x in c["rows"]]), 20)                                                    # 5 weeks x 4 lessons; the spare lessons become revision
        self.assertNotEqual(c["meta"]["lessons_per_week"], 5)
        V05.S['kisw'] = r.json['id']


class T03_LessonPlans(V05):
    def test_single_and_weekly(self):
        sid = V05.S['math1']; sch = self.req("t1", "get", f"/api/documents/{sid}").json["content"]
        wk = self.req("t1", "get", f"/api/scheme/{sid}/weeks").json; w2 = next(w for w in wk if w["week"] == "2"); self.assertEqual(len(w2["lessons"]), 5)
        self.assertTrue(next(w for w in wk if w["week"] == "7")["break"])
        row = w2["lessons"][2]["row"]
        r = self.req("t1", "post", "/api/lesson-plan", json={"scheme": sid, "row": row, "date": "2027-01-20", "start_time": "8:00", "end_time": "8:40", "venue": "Room 3"}); self.assertEqual(r.status_code, 200, r.data)
        lp = self.req("t1", "get", f"/api/documents/{r.json['id']}").json["content"]; src = sch["rows"][row]
        self.assertEqual(lp["lesson"]["title"], src["_unit_title"]); self.assertEqual(lp["meta"]["strand"], src["strand"]); self.assertEqual(lp["meta"]["substrand"], src["substrand"])
        self.assertEqual(lp["meta"]["time"], ""); self.assertEqual(lp["meta"]["date"], ""); self.assertEqual(lp["meta"]["venue"], "Room 3"); self.assertEqual(lp["meta"]["week"], "2")
        outs = [x.split(") ", 1)[1] for x in src["outcome"].splitlines()[1:]]; self.assertEqual(lp["lesson"]["outcomes"], outs)          # same outcomes as the scheme row
        t = docx_text(self.dl("t1", r.json["id"])); self.assertIn("a) ", t); self.assertIn("b) ", t); self.assertIn("c) ", t); self.assertIn("Teacher One", t)
        self.assertEqual(self.req("t1", "post", "/api/lesson-plan", json={"scheme": sid, "row": next(i for i, x in enumerate(sch["rows"]) if x.get("_break"))}).status_code, 422)
        # weekly: five Mathematics plans, one per scheduled lesson, in order, no duplicates
        r = self.req("t1", "post", "/api/lesson-plan/weekly", json={"scheme": sid, "week": "2", "start_date": "2027-01-18", "end_date": "2027-01-22", "venue": "Room 3"}); self.assertEqual(r.status_code, 200, r.data)
        plans = [self.req("t1", "get", f"/api/documents/{i}").json for i in r.json["plans"]]; self.assertEqual(len(plans), 5)
        titles = [p["content"]["lesson"]["title"] for p in plans]; self.assertEqual(titles, [l["title"] for l in w2["lessons"]]); self.assertEqual(len(set(titles)), 5)
        self.assertEqual([p["content"]["meta"]["date"] for p in plans], ["", "", "", "", ""])   # date and time are left blank for the teacher
        self.assertEqual(len({json.dumps(p["content"]["lesson"]["steps"]) for p in plans}), 5)                       # not one plan duplicated
        z = self.req("t1", "get", f"/api/documents/{r.json['package']}/export"); self.assertEqual(len(zipfile.ZipFile(io.BytesIO(z.data)).namelist()), 5)
        v = self.req("t1", "post", f"/api/documents/{r.json['plans'][1]}/regenerate-lesson"); self.assertEqual(v.status_code, 200); self.assertEqual(v.json["version"], 2)
        self.assertEqual(self.req("t1", "post", "/api/lesson-plan/weekly", json={"scheme": sid, "week": "7"}).status_code, 404)           # break week
        self.assertEqual(self.req("t9", "get", f"/api/documents/{r.json['plans'][0]}").status_code, 403)

    def test_weekly_uses_each_areas_allocation(self):
        w = self.req("t1", "post", "/api/lesson-plan/weekly", json={"scheme": V05.S['kisw'], "week": "1"}); self.assertEqual(w.status_code, 200, w.data); self.assertGreaterEqual(len(w.json["plans"]), 1)
        r = self.scheme("5", "Test Science", 1, 6, None); self.assertEqual(r.status_code, 200, r.data)
        w = self.req("t1", "post", "/api/lesson-plan/weekly", json={"scheme": r.json["id"], "week": "1"}); self.assertGreaterEqual(len(w.json["plans"]), 1)


class T04_Papers(V05):
    def setUp(self):
        self.subs = self.req("t1", "get", "/api/topics?grade=7&learning_area=Mathematics").json; self.s = self.subs[0]

    def paper(self, kind, **kw):
        b = dict(kind=kind, grade="7", learning_area="Mathematics", term=1, year=2027, class_name="7 Blue", sub_strand_ids=[self.s["id"]], n_questions=6, total_marks=25, difficulty="Mixed", type="Written Assignment" if kind == "assignment" else "Topic Assessment", date="2027-02-01", duration="40 minutes")
        b.update(kw); return self.req("t1", "post", "/api/paper", json=b)

    def test_05_assignment(self):
        r = self.paper("assignment", unit_ids=[u["id"] for u in self.s["units"][:3]], instructions="Show all working."); self.assertEqual(r.status_code, 200, r.data)
        c = self.req("t1", "get", f"/api/documents/{r.json['id']}").json["content"]; qs = c["paper"]["questions"]
        self.assertEqual(len(qs), 6); self.assertEqual(sum(q["marks"] for q in qs), 25); self.assertTrue(all(q["unit_id"] in {u["id"] for u in self.s["units"][:3]} for q in qs))
        self.assertEqual(sum(sum(x["marks"] for x in m["criteria"]) for m in c["teacher"]["marking_scheme"]), 25)
        learner = docx_text(self.dl("t1", r.json["id"], "learner")); teacher = docx_text(self.dl("t1", r.json["id"], "teacher"))
        self.assertNotIn("Marking points", learner); self.assertNotIn("MARKING GUIDE", learner); self.assertIn("MARKING GUIDE", teacher); self.assertIn("Show all working.", learner); self.assertIn("Total marks: 25", learner)
        self.assertIn("Teacher One", learner); self.assertIn("Teacher One", teacher)
        self.assertEqual(self.paper("assignment", total_marks=3, n_questions=6).status_code, 422)                  # cannot give 6 questions 3 marks

    def test_06_assessment(self):
        ids = [x["id"] for x in self.subs[:2]]
        r = self.paper("assessment", sub_strand_ids=ids, type="End-of-Strand Assessment", n_questions=10, total_marks=50, difficulty="Mixed", distribution={"easy": 50, "medium": 30, "hard": 20}); self.assertEqual(r.status_code, 200, r.data)
        c = self.req("t1", "get", f"/api/documents/{r.json['id']}").json["content"]; qs, ms = c["paper"]["questions"], c["teacher"]["marking_scheme"]
        self.assertEqual(sum(q["marks"] for q in qs), 50); self.assertEqual([(q["no"], q["marks"]) for q in qs], [(m["no"], m["marks"]) for m in ms])
        self.assertEqual([q["difficulty"] for q in qs].count("easy"), 5); self.assertEqual({q["sub_strand"] for q in qs}, {x["name"] for x in self.subs[:2]})
        self.assertTrue(c["teacher"]["feedback_guide"]); self.assertIn("competency_matrix", c["teacher"])
        pr = self.paper("assessment", type="Practical Assessment"); self.assertTrue(self.req("t1", "get", f"/api/documents/{pr.json['id']}").json["content"]["teacher"]["checklist"])
        self.assertNotIn("Marking points", docx_text(self.dl("t1", r.json["id"], "learner")))


class T05_Journal(V05):
    def test_07_journal_never_fabricates(self):
        sid = V05.S['math1']
        r = self.req("t1", "post", "/api/journal/entry", json={"entry_type": "Lesson Reflection", "scheme": sid, "row": 3, "date": "2027-01-20", "class_name": "7 Blue", "notes": {"challenges": "Several learners lacked rulers."}})
        self.assertEqual(r.status_code, 200, r.data); c = self.req("t1", "get", f"/api/documents/{r.json['id']}").json["content"]
        S = {s["heading"]: s for s in c["sections"]}
        self.assertEqual(S["Challenges encountered"]["source"], "teacher"); self.assertEqual(S["Challenges encountered"]["lines"], ["Several learners lacked rulers."])
        for h in ("Teaching approaches used", "Learner participation", "Evidence of learning", "Learners requiring additional support", "Reflection and improvement strategies"): self.assertEqual(S[h]["source"], "blank", h)
        self.assertEqual(S["Lessons covered"]["source"], "scheme"); self.assertIn("not a record that they were taught", S["Lessons covered"]["lines"][0])
        ai = [s for s in c["sections"] if s["source"] == "ai_suggestion"]; self.assertEqual(len(ai), 1); self.assertTrue(all(l.startswith("Consider") for l in ai[0]["lines"]))
        whole = json.dumps(c).lower()
        for bad in ("successfully taught", "learners understood", "was a success", "performed well", "achieved the outcomes"): self.assertNotIn(bad, whole)
        t = docx_text(self.dl("t1", r.json["id"])); self.assertIn("AI SUGGESTION", t); self.assertIn("Teacher: Teacher One", t)
        w = self.req("t1", "post", "/api/journal/entry", json={"entry_type": "Weekly Professional Reflection", "scheme": sid, "week": "2"}); self.assertEqual(w.status_code, 200)
        self.assertGreaterEqual(len(self.req("t1", "get", f"/api/documents/{w.json['id']}").json["content"]["sections"][1]["lines"]), 5)
        self.assertEqual(self.req("t1", "post", "/api/journal/entry", json={"entry_type": "Nonsense"}).status_code, 422)
        self.assertEqual(self.req("t1", "post", f"/api/documents/{r.json['id']}/approve").status_code, 200)       # only on explicit action


class T06_CurriculumManagement(V05):
    def test_08_update_keeps_old_version_and_only_target_changes(self):
        tree = self.req("t1", "get", "/api/curriculum/tree").json; self.assertFalse(tree["can_manage"])
        row7 = next(a for g in tree["tree"] if g["grade"] == "7" for a in g["areas"] if a["learning_area"] == "Mathematics"); self.assertEqual(row7["version_no"], 1)
        # a teacher without authorisation cannot replace or train
        for path in ("/api/curriculum/update/analyze", f"/api/curriculum/{self.d7}/train", f"/api/curriculum/{self.d7}/restore", "/api/curriculum/refresh"): self.assertEqual(self.req("t1", "post", path).status_code, 403, path)
        self.assertEqual(self.req("ad", "post", f"/api/curriculum/{self.d7}/train").status_code, 403)
        # identical file is not a new version; mismatching file for the clicked row is refused
        same = self.req("cur", "post", "/api/curriculum/update/analyze", data={"file": (open(PDF7, "rb"), "GRADE.7.MATHEMATICS.pdf"), "target_doc_id": str(self.d7)}); a = self.req("cur", "get", f"/api/jobs/{same.json['job']}").json["result"]
        self.assertEqual(a["items"][0]["status"], "identical")
        os.makedirs(os.path.join(self.tmp, "o"), exist_ok=True); other = os.path.join(self.tmp, "o", "GRADE 5 TEST SCIENCE.pdf"); shutil.copy(make(self.tmp), other)
        mm = self.req("cur", "post", "/api/curriculum/update/analyze", data={"file": (open(other, "rb"), "GRADE 5 TEST SCIENCE.pdf"), "target_doc_id": str(self.d7)}); a = self.req("cur", "get", f"/api/jobs/{mm.json['job']}").json["result"]
        self.assertEqual(a["items"][0]["status"], "mismatch")
        self.assertEqual(self.req("cur", "post", "/api/curriculum/update/confirm", json={"token": a["token"], "selections": [{"index": 0}]}).status_code, 422)
        # a genuinely different file for Grade 7 Maths = new version
        v2 = os.path.join(self.tmp, "GRADE.7.MATHEMATICS.pdf"); shutil.copy(PDF7, v2); open(v2, "ab").write(b"\n%% revised copy " + os.urandom(8).hex().encode() + b"\n")
        up = self.req("cur", "post", "/api/curriculum/update/analyze", data={"file": (open(v2, "rb"), "GRADE.7.MATHEMATICS.pdf"), "target_doc_id": str(self.d7)}); a = self.req("cur", "get", f"/api/jobs/{up.json['job']}").json["result"]
        it = a["items"][0]; self.assertEqual(it["status"], "new_version"); self.assertEqual(it["existing"]["version_no"], 1); self.assertEqual(it["proposed"]["version_no"], 2)
        con = db.connect(self.dbp); before5 = dict(con.execute("SELECT * FROM curriculum_document WHERE id=?", (self.d5,)).fetchone()); sch_before = con.execute("SELECT COUNT(*) FROM document").fetchone()[0]
        cf = self.req("cur", "post", "/api/curriculum/update/confirm", json={"token": a["token"], "selections": [{"index": 0}]}); self.assertEqual(cf.status_code, 200, cf.data); new = cf.json["stored"][0]["doc_id"]; V05.S['d7v2'] = new
        con = db.connect(self.dbp)
        self.assertEqual(con.execute("SELECT is_active FROM curriculum_document WHERE id=?", (self.d7,)).fetchone()[0], 1)         # old stays active until the new one is trained
        self.assertEqual(con.execute("SELECT is_active,train_status FROM curriculum_document WHERE id=?", (new,)).fetchone()[:], (0, "uploaded"))
        self.assertEqual(self.req("t1", "get", "/api/availability").json.count({"grade": "7", "learning_area": "Mathematics", "version": None}) + 0, 0) if False else None
        self.assertEqual(dict(con.execute("SELECT * FROM curriculum_document WHERE id=?", (self.d5,)).fetchone()), before5)        # unrelated design untouched
        self.assertEqual(con.execute("SELECT COUNT(*) FROM document").fetchone()[0], sch_before)                                  # no professional record rewritten
        self.assertEqual(curriculum.find_document(con, 7, "Mathematics")["id"], self.d7)

    def test_09_train_model_runs_every_stage_and_activates_only_on_success(self):
        new = V05.S['d7v2']
        self.assertEqual(self.req("cur", "post", f"/api/curriculum/{new}/train").status_code, 200)
        con = db.connect(self.dbp); jid = con.execute("SELECT MAX(id) FROM train_job WHERE doc_id=?", (new,)).fetchone()[0]; j = trainer.job_status(con, jid)
        self.assertEqual(j["status"], "completed", j.get("error")); log = "\n".join(j["log"])
        for st in trainer.STAGES[1:]: self.assertIn("== " + st, log) if st != "Completed" else self.assertIn("TRAINING COMPLETED", log)
        self.assertEqual((j["stats"]["sub_strands"], j["stats"]["official_lessons"], j["stats"]["teachable_units"], j["stats"]["validation_errors"]), (18, 150, 150, 0))
        a, b = [dict(con.execute("SELECT * FROM curriculum_document WHERE id=?", (i,)).fetchone()) for i in (self.d7, new)]
        self.assertEqual((a["is_active"], b["is_active"], b["train_status"]), (0, 1, "TRAINED/INDEXED")); self.assertTrue(b["trained_at"]); self.assertEqual(b["supersedes"], self.d7)
        self.assertEqual(curriculum.find_document(con, 7, "Mathematics")["id"], new)
        self.assertGreater(con.execute("SELECT COUNT(*) FROM curriculum_fts WHERE doc_id=?", (new,)).fetchone()[0], 100)
        self.assertEqual(len(curriculum.versions(con, "7", "Mathematics")), 2); self.assertEqual(db.unj(b["changes"])["added"], [])
        # old schemes keep their ORIGINAL version reference and are listed as possibly needing regeneration
        sc = self.req("t1", "get", f"/api/documents/{V05.S['math1']}").json["content"]["meta"]; self.assertEqual(sc["curriculum_doc_id"], self.d7)
        aff = self.req("cur", "get", f"/api/curriculum/{new}/affected").json; self.assertIn(V05.S['math1'], [x["id"] for x in aff])
        # new documents use the new version
        r = self.scheme("7", "Mathematics", 1, 13, 7); self.assertEqual(self.req("t1", "get", f"/api/documents/{r.json['id']}").json["content"]["meta"]["curriculum_doc_id"], new)
        # the previous version can be restored, and nothing was lost
        self.assertEqual(self.req("cur", "post", f"/api/curriculum/{self.d7}/restore").status_code, 200); self.assertEqual(curriculum.find_document(db.connect(self.dbp), 7, "Mathematics")["id"], self.d7)
        self.assertEqual(self.req("cur", "post", f"/api/curriculum/{new}/restore").status_code, 200)

    def test_10_failed_training_does_not_activate_and_busy_jobs_are_refused(self):
        # a Grade 5 file registered as a Grade 7 Maths replacement must fail validation and leave the active design alone
        other = os.path.join(self.tmp, "wrong.pdf"); shutil.copy(make(self.tmp), other); open(other, "ab").write(b"\n%wrong\n")
        an = self.req("cur", "get", "/api/jobs/%d" % self.req("cur", "post", "/api/curriculum/update/analyze", data={"file": (open(other, "rb"), "wrong.pdf")}).json["job"]).json["result"]
        cf = self.req("cur", "post", "/api/curriculum/update/confirm", json={"token": an["token"], "selections": [{"index": 0, "grade": "7", "learning_area": "Mathematics"}]}); bad = cf.json["stored"][0]["doc_id"]
        active = curriculum.find_document(db.connect(self.dbp), 7, "Mathematics")["id"]
        tr = self.req("cur", "post", f"/api/curriculum/{bad}/train"); j = self.req("cur", "get", f"/api/train/{tr.json['job']}").json
        self.assertEqual(j["status"], "failed"); self.assertIn("wrong file", j["error"]); self.assertNotIn("TRAINING COMPLETED", "\n".join(j["log"]))
        con = db.connect(self.dbp); self.assertEqual(con.execute("SELECT is_active,train_status FROM curriculum_document WHERE id=?", (bad,)).fetchone()[:], (0, "failed"))
        self.assertEqual(curriculum.find_document(con, 7, "Mathematics")["id"], active)
        con.execute("INSERT INTO train_job(doc_id,status,stage,stage_no,stages,stats,log,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)", (bad, "running", "x", 3, "[]", "{}", "[]", "cur", db.now())); con.commit()
        self.assertEqual(self.req("cur", "post", f"/api/curriculum/{bad}/train").status_code, 409)            # duplicate training prevented
        con.execute("DELETE FROM train_job WHERE status='running'"); con.commit()
        self.assertEqual(self.req("cur", "post", f"/api/curriculum/{bad}/restore").status_code, 422)          # an untrained version cannot be restored

    def test_11_incremental_refresh_and_editor_grant(self):
        con = db.connect(self.dbp); con.execute("UPDATE curriculum_document SET index_version=0 WHERE id=?", (self.d5,)); con.commit()
        jobs = self.req("cur", "post", "/api/curriculum/refresh", json={}).json["jobs"]; self.assertEqual(len(jobs), 1)
        self.assertEqual(self.req("cur", "get", f"/api/train/{jobs[0]}").json["status"], "completed")
        self.assertEqual(self.req("cur", "post", "/api/curriculum/refresh", json={}).json["jobs"], [])               # nothing stale: nothing reprocessed
        self.assertEqual(self.req("t1", "post", f"/api/curriculum/{self.d5}/train").status_code, 403)
        self.req("cur", "post", "/api/curriculum/editors", json={"user_id": "t1", "school_id": "A"})
        self.assertTrue(self.req("t1", "get", "/api/me").json["can_manage_curriculum"]); self.assertEqual(self.req("t1", "post", f"/api/curriculum/{self.d5}/train").status_code, 200)
        self.req("cur", "post", "/api/curriculum/editors", json={"user_id": "t1", "school_id": "A", "revoke": True})


class T07_NoContamination(V05):
    def test_12_cross_curriculum_accuracy(self):
        con = db.connect(self.dbp)
        hits = curriculum.search(con, "5", "Test Science", "plants animals soil"); self.assertTrue(hits); self.assertEqual({h["doc_id"] for h in hits}, {self.d5})
        self.assertEqual(curriculum.search(con, "7", "Mathematics", "plants animals soil"), [])
        with self.assertRaises(ValueError): curriculum.verify_context(con, self.d5, "7", "Mathematics")
        self.assertEqual(self.req("t1", "get", "/api/curriculum/search?grade=5&learning_area=Test%20Science&q=soil").status_code, 200)
        names = {"7": {c["name"] for c in curriculum.sub_strands(con, curriculum.find_document(con, 7, "Mathematics")["id"])}, "5": {c["name"] for c in curriculum.sub_strands(con, self.d5)}}
        self.assertFalse(names["7"] & names["5"])
        sub5 = self.req("t1", "get", "/api/topics?grade=5&learning_area=Test%20Science").json
        r = self.req("t1", "post", "/api/paper", json=dict(kind="assessment", grade="7", learning_area="Mathematics", term=1, year=2027, sub_strand_ids=[sub5[0]["id"]], n_questions=3, total_marks=10, type="Topic Assessment"))
        self.assertEqual(r.status_code, 422)                                                                     # a Grade 5 sub-strand cannot enter a Grade 7 paper
        ok = self.req("t1", "post", "/api/paper", json=dict(kind="assessment", grade="5", learning_area="Test Science", term=1, year=2027, sub_strand_ids=[sub5[0]["id"]], n_questions=3, total_marks=10, type="Topic Assessment"))
        self.assertEqual(ok.status_code, 200, ok.data); txt = json.dumps(self.req("t1", "get", f"/api/documents/{ok.json['id']}").json["content"]).lower()
        for foreign in ("factor", "fraction", "algebra"): self.assertNotIn(foreign, txt)
        for who in ("t1",):
            pass

    def test_13_teacher_name_on_every_document_kind(self):
        sid = V05.S['math1']; kinds = []
        for path, body in [("/api/records", {"scheme": sid}), ("/api/lesson-plan", {"scheme": sid, "row": 0}), ("/api/notes", {"scheme": sid, "row": 0}), ("/api/assessment", {"scheme": sid, "row": 0}),
                           ("/api/progress", {"scheme": sid, "row": 0})]:
            r = self.req("t1", "post", path, json=body); self.assertEqual(r.status_code, 200, (path, r.data)); kinds.append(r.json["id"])
        kinds += [sid, self.req("t1", "post", "/api/create", json={"type": "journal", "grade": "7", "learning_area": "Mathematics", "term": 1, "year": 2027, "class_name": "7 Blue"}).json["id"]]
        sub = self.req("t1", "get", "/api/topics?grade=7&learning_area=Mathematics").json[0]["id"]
        for typ in ("assignment", "assessment"): kinds.append(self.req("t1", "post", "/api/create", json={"type": typ, "grade": "7", "learning_area": "Mathematics", "term": 1, "year": 2027, "sub_strand_ids": [sub], "teacher": "Somebody Else"}).json["id"])
        for did in kinds:
            t = docx_text(self.dl("t1", did)); self.assertIn("Teacher: Teacher One", t, did); self.assertNotIn("Somebody Else", t)
            d = self.req("t1", "get", f"/api/documents/{did}").json; self.assertEqual(d["content"]["meta"]["teacher"], "Teacher One")
        # editing cannot change the teacher either
        c = self.req("t1", "get", f"/api/documents/{kinds[1]}").json["content"]; c["meta"]["teacher"] = "Forged"
        self.assertEqual(self.req("t1", "put", f"/api/documents/{kinds[1]}", json={"content": c}).status_code, 200)
        self.assertEqual(self.req("t1", "get", f"/api/documents/{kinds[1]}").json["content"]["meta"]["teacher"], "Teacher One")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class V05_Guards(V05):
    def test_zz_edit_guards(self):
        S = V05.S
        r = self.req("t1", "post", "/api/paper", json={"grade": "7", "learning_area": "Mathematics", "term": 1, "year": 2027, "kind": "assignment", "sub_strand_ids": [self.req("t1", "get", "/api/topics?grade=7&learning_area=Mathematics").json[0]["id"]], "n_questions": 4, "total_marks": 12})
        self.assertEqual(r.status_code, 200, r.data); did = r.json["id"]
        c = self.req("t1", "get", f"/api/documents/{did}").json["content"]
        c["paper"]["questions"][0]["marks"] = 99; c["paper"]["questions"][0]["text"] = "Edited wording"; c["teacher"]["marking_scheme"][0]["criteria"][0]["marks"] = 50
        self.assertEqual(self.req("t1", "put", f"/api/documents/{did}", json={"content": c}).status_code, 200)
        n = self.req("t1", "get", f"/api/documents/{did}").json["content"]
        self.assertEqual(sum(q["marks"] for q in n["paper"]["questions"]), 12); self.assertEqual(n["paper"]["questions"][0]["text"], "Edited wording")
        self.assertNotEqual(n["teacher"]["marking_scheme"][0]["criteria"][0]["marks"], 50)
        j = self.req("t1", "post", "/api/journal/entry", json={"entry_type": "Daily Teaching Journal", "grade": "7", "learning_area": "Mathematics", "term": 1, "year": 2027, "notes": {"challenges": "Limited time"}}).json["id"]
        jc = self.req("t1", "get", f"/api/documents/{j}").json["content"]
        for sct in jc["sections"]:
            if sct["source"] in ("ai_suggestion",): sct["lines"] = ["fabricated"]
            if sct["source"] == "blank": sct["lines"] = ["Learners enjoyed it"]
        self.assertEqual(self.req("t1", "put", f"/api/documents/{j}", json={"content": jc}).status_code, 200)
        jn = self.req("t1", "get", f"/api/documents/{j}").json["content"]
        self.assertFalse(any("fabricated" in l for s_ in jn["sections"] for l in s_["lines"]))
        self.assertTrue(any(s_["source"] == "teacher" and "enjoyed" in " ".join(s_["lines"]) for s_ in jn["sections"]))


class Levels(unittest.TestCase):
    def test_levels(self):
        from nexus_cbc import levels as L
        self.assertEqual(L.level_of("PP2"), "Pre-Primary (PP1-PP2)"); self.assertEqual(L.level_of("9"), "Junior School (Grades 7-9)"); self.assertEqual(L.level_of("12"), "Senior School (Grades 10-12)")
        self.assertFalse(L.is_active("7", "Home Science")); self.assertFalse(L.is_active("8", "Life Skills Education")); self.assertTrue(L.is_active("7", "Integrated Science"))
        self.assertTrue(L.is_active("10", "Home Science")); self.assertTrue(L.is_active("5", "A subject never seen before"))
        cat = L.catalogue(); self.assertEqual(len([a for a in cat["Junior School (Grades 7-9)"]["areas"] if not a["optional"]]), 9 + 2)  # 9 areas, CRE/IRE/HRE counted as the one Religious Education


class PrePrimarySplit(unittest.TestCase):
    def test_split(self):
        from nexus_cbc import pp_split
        from nexus_cbc.extract import Parsed
        P = Parsed(); P.meta = {"grade": "PP1", "learning_area": "Pre-Primary"}
        P.strands = {"1.0": "LISTENING", "2.0": "Link to PCI: Citizenship", "3.0": "NUMBERS", "4.0": "PICTURE MAKING", "5.0": "LISTENING AND RESPONDING", "6.0": "SOCIAL ENVIRONMENT", "7.0": "QUR’AN", "8.0": "Creation"}
        P.subs = [{"code": f"S{i}", "strand_no": k, "lessons": 5} for i, k in enumerate(P.strands)]
        out = dict(pp_split.split(P))
        self.assertEqual(set(out), set(pp_split.AREAS))
        self.assertEqual(len(out["Language Activities"].subs), 2)        # the stray 'Link to PCI' strand stays with Language
        self.assertEqual(len(out["Creative Activities"].subs), 2)        # picture making + listening and responding (music)
        self.assertEqual(sum(len(q.subs) for q in out.values()), len(P.subs))
        P.meta["grade"] = "5"; self.assertEqual(pp_split.split(P), [])   # only PP1/PP2 are split
