import os, sys, io, json, time, zipfile, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["NEXUS_SSO_SECRET"] = "shared-sso-secret"; os.environ["NEXUS_CBC_SECRET"] = "test-secret"
from nexus_cbc import auth, db
from nexus_cbc.web import create_app
from tests.make_fixture import make

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDF7 = os.path.join(ROOT, "data/in/GRADE.7.MATHEMATICS.pdf")
os.environ["NEXUS_REVIEWED_DIR"] = os.path.join(ROOT, "data/reviewed")


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.app = create_app(db_path=os.path.join(cls.tmp, "a.sqlite"), data_dir=cls.tmp, testing=True)
        cls.c = cls.app.test_client()
        con = db.connect(os.path.join(cls.tmp, "a.sqlite"))
        for sid, uid, nm, role in [("A", "cur", "Curriculum Admin", "curriculum_admin"), ("A", "t1", "Teacher One", "teacher"), ("A", "ad", "School Admin", "admin"), ("B", "t9", "Teacher Nine", "teacher"), ("B", "adb", "Admin B", "admin")]:
            auth.create_user(con, sid, uid, nm, role, "pass1234", school_name="School " + sid)
        con.close()
        cls.tok = {u: cls.login(s, u) for s, u in [("A", "cur"), ("A", "t1"), ("A", "ad"), ("B", "t9"), ("B", "adb")]}
        z = os.path.join(cls.tmp, "c.zip"); fx = make(cls.tmp)
        with zipfile.ZipFile(z, "w") as zf: zf.write(PDF7, "g7.pdf"); zf.write(fx, "g5.pdf")
        cls.zip = z

    @classmethod
    def login(cls, s, u):
        r = cls.c.post("/api/login", json={"school_id": s, "user_id": u, "password": "pass1234"}); assert r.status_code == 200, r.data; return r.json["token"]

    def req(self, who, method, path, **kw):
        kw.setdefault("headers", {})["Authorization"] = "Bearer " + self.tok[who]
        return getattr(self.c, method)(path, **kw)


class T01_Auth(Api):
    def test_login_and_guard(self):
        self.assertEqual(self.c.post("/api/login", json={"school_id": "A", "user_id": "t1", "password": "bad"}).status_code, 401)
        self.assertEqual(self.c.get("/api/me").status_code, 401)
        self.assertEqual(self.c.get("/api/me", headers={"Authorization": "Bearer junk"}).status_code, 401)
        self.assertEqual(self.req("t1", "get", "/api/me").json["role"], "teacher")

    def test_roles(self):
        self.assertEqual(self.req("t1", "post", "/api/curriculum/ingest").status_code, 403)
        self.assertEqual(self.req("ad", "post", "/api/curriculum/ingest").status_code, 403)
        self.assertEqual(self.req("t1", "put", "/api/school", json={"name": "x", "settings": {}}).status_code, 403)
        self.assertEqual(self.req("t1", "get", "/api/users").status_code, 403)

    def test_sso(self):
        p = {"school_id": "NX1", "school_name": "Nexus School", "user_id": "u77", "name": "Mwalimu", "role": "teacher", "exp": int(time.time()) + 60}
        r = self.c.post("/api/sso", json={"token": auth.sign(p, "shared-sso-secret")}); self.assertEqual(r.status_code, 200)
        me = self.c.get("/api/me", headers={"Authorization": "Bearer " + r.json["token"]}).json
        self.assertEqual((me["school"], me["name"], me["role"]), ("Nexus School", "Mwalimu", "teacher"))
        self.assertEqual(self.c.post("/api/sso", json={"token": auth.sign(p, "wrong")}).status_code, 401)
        p["exp"] = int(time.time()) - 5; self.assertEqual(self.c.post("/api/sso", json={"token": auth.sign(p, "shared-sso-secret")}).status_code, 401)
        p.update(exp=int(time.time()) + 60, role="superuser"); self.assertEqual(self.c.post("/api/sso", json={"token": auth.sign(p, "shared-sso-secret")}).status_code, 401)

    def test_security_headers_and_ui(self):
        r = self.c.get("/"); self.assertEqual(r.status_code, 200); self.assertIn("frame-ancestors", r.headers["Content-Security-Policy"])
        self.assertEqual(self.c.get("/static/app.js").status_code, 200)


class V: N = 0


class T02_Flow(Api):
    def test_full_flow(self):
        # curriculum admin ingests ZIP (background job runs inline in tests)
        r = self.req("cur", "post", "/api/curriculum/ingest", data={"file": (open(self.zip, "rb"), "c.zip")}, content_type="multipart/form-data")
        job = self.req("cur", "get", f"/api/jobs/{r.json['job']}").json
        self.assertEqual(job["status"], "done", job); self.assertEqual(job["result"]["totals"]["documents_ingested"], 2)
        libs = self.req("t1", "get", "/api/curriculum").json; self.assertEqual({(d["grade"], d["learning_area"]) for d in libs}, {("7", "Mathematics"), ("5", "Test Science")})
        self.assertEqual(self.req("t1", "get", "/api/availability").json, [])             # no units yet
        d7 = next(d for d in libs if d["grade"] == "7")
        j = self.req("cur", "post", f"/api/curriculum/{d7['id']}/generate-units", json={}).json["job"]
        res = self.req("cur", "get", f"/api/jobs/{j}").json; self.assertEqual(res["status"], "done")
        self.assertTrue(all(c["validation"] == "PASS" for c in res["result"]["coverage"]))
        self.assertEqual(sum(c["generated_units"] for c in res["result"]["coverage"]), 150)
        self.assertEqual(self.req("t1", "get", "/api/availability").json[0]["grade"], "7")
        subs = self.req("t1", "get", f"/api/curriculum/{d7['id']}/substrands").json; fac = next(s for s in subs if s["name"] == "Factors")
        det = self.req("t1", "get", f"/api/substrand/{fac['id']}").json; self.assertEqual(len(det["units_list"]), 7)
        self.assertEqual(self.req("t1", "post", f"/api/substrand/{fac['id']}/approve-units").status_code, 403)
        self.assertEqual(self.req("cur", "post", f"/api/substrand/{fac['id']}/approve-units").status_code, 200)

        # school settings
        st = {"year": 2027, "lessons_per_week": 5, "term_teaching_weeks": {"1": list(range(1, 12))}, "classes": [{"name": "7 Blue", "roll": "41", "venue": "Room 7B", "lesson_time": "8:40-9:20", "learners": [{"adm": "1", "name": "A"}]}]}
        self.assertEqual(self.req("ad", "put", "/api/school", json={"name": "School A", "settings": st}).status_code, 200)

        # teacher generates scheme -> lesson plan (the administrator has entered the weekly allocation from the timetable)
        self.assertEqual(self.req("ad", "put", "/api/allocations", json={"grade": "7", "learning_area": "Mathematics", "lessons_per_week": 5, "source": "timetable"}).status_code, 200)
        sch = self.req("t1", "post", "/api/scheme", json={"grade": "7", "learning_area": "Mathematics", "term": 1, "class_name": "7 Blue"}); self.assertEqual(sch.status_code, 200, sch.data)
        sid = sch.json["id"]; doc = self.req("t1", "get", f"/api/documents/{sid}").json
        N = len([r for r in doc["content"]["rows"] if r.get("_unit_id")]); self.assertEqual(N, doc["content"]["meta"]["coverage"]["units_in_term"]); self.assertGreater(N, 40); V.N = N; self.assertEqual(doc["content"]["meta"]["class_name"], "7 Blue")   # the term carries its calendar share of the year
        row = next(i for i, r in enumerate(doc["content"]["rows"]) if r["substrand"] == "Factors")
        lp = self.req("t1", "post", "/api/lesson-plan", json={"scheme": sid, "row": row, "date": "14/01/2027"}); self.assertEqual(lp.status_code, 200, lp.data)
        lpd = self.req("t1", "get", f"/api/documents/{lp.json['id']}").json
        self.assertEqual(lpd["content"]["meta"]["roll"], 41); self.assertEqual(lpd["content"]["meta"]["venue"], "Room 7B")
        for k in ("notes", "assessment", "progress"):
            self.assertEqual(self.req("t1", "post", f"/api/{k}", json={"scheme": sid, "row": row}).status_code, 200)
        self.assertEqual(self.req("t1", "post", "/api/records", json={"scheme": sid}).status_code, 200)

        # editing: scheme rows locked to units; strand cannot be forged; KIQ cannot be rewritten
        c = doc["content"]; c["rows"][0]["strand"] = "HACKED"; c["rows"][0]["assessment"] = "Oral questions only"; c["rows"][0]["_unit_id"] = 999999
        self.assertEqual(self.req("t1", "put", f"/api/documents/{sid}", json={"content": c}).status_code, 200)
        c2 = self.req("t1", "get", f"/api/documents/{sid}").json["content"]
        self.assertEqual(c2["rows"][0]["assessment"], "Oral questions only"); self.assertNotEqual(c2["rows"][0]["_unit_id"], 999999)
        c["rows"].pop(); self.assertEqual(self.req("t1", "put", f"/api/documents/{sid}", json={"content": c}).status_code, 422)
        L = lpd["content"]; L["lesson"]["kiq"] = ["Invented?"]; L["lesson"]["conclusion"] = ["My own conclusion"]; L["meta"]["time"] = "10:00"
        self.assertEqual(self.req("t1", "put", f"/api/documents/{lp.json['id']}", json={"content": L}).status_code, 200)
        L2 = self.req("t1", "get", f"/api/documents/{lp.json['id']}").json["content"]
        self.assertNotIn("Invented?", L2["lesson"]["kiq"]); self.assertEqual(L2["lesson"]["conclusion"], ["My own conclusion"]); self.assertEqual(L2["meta"]["time"], "10:00")
        # regenerate a section only
        self.assertEqual(self.req("t1", "post", f"/api/documents/{lp.json['id']}/regenerate", json={"section": "steps"}).status_code, 200)
        L3 = self.req("t1", "get", f"/api/documents/{lp.json['id']}").json["content"]; self.assertEqual(L3["lesson"]["conclusion"], ["My own conclusion"])

        # exports
        for fmt, magic in (("docx", b"PK"), ("pdf", b"%PDF")):
            r = self.req("t1", "get", f"/api/documents/{lp.json['id']}/export?format={fmt}"); self.assertEqual(r.status_code, 200); self.assertTrue(r.data.startswith(magic))
        self.assertEqual(self.req("t1", "get", f"/api/documents/{sid}/export?format=exe").status_code, 400)

        # approval is explicit; approved docs cannot be edited
        self.assertTrue(self.req("t1", "get", f"/api/documents/{sid}").json["status"].startswith("DRAFT"))
        self.assertTrue(self.req("t1", "post", f"/api/documents/{sid}/approve").json["status"].startswith("APPROVED"))
        self.assertEqual(self.req("t1", "put", f"/api/documents/{sid}", json={"content": c2}).status_code, 403)
        self.assertEqual([h["action"] for h in self.req("t1", "get", f"/api/documents/{sid}/history").json][-1], "approved")

        # isolation
        self.assertEqual(self.req("t9", "get", f"/api/documents/{sid}").status_code, 403)
        self.assertEqual(self.req("adb", "get", f"/api/documents/{sid}").status_code, 403)
        self.assertEqual(self.req("ad", "get", f"/api/documents/{sid}").status_code, 200)          # own-school admin oversight
        self.assertEqual(self.req("t9", "get", "/api/documents").json, [])
        self.assertEqual(len(self.req("t1", "get", "/api/documents").json), 6)

        # full set job
        j = self.req("t1", "post", "/api/full-set", json={"scheme": sid}).json["job"]
        fs = self.req("t1", "get", f"/api/jobs/{j}").json; self.assertEqual(fs["status"], "done", fs["result"]); self.assertEqual(len(fs["result"]["lessons"]), V.N)

    def test_logo_validation(self):
        bad = self.req("ad", "post", "/api/school/logo", data={"file": (io.BytesIO(b"not an image"), "x.png")}, content_type="multipart/form-data"); self.assertEqual(bad.status_code, 422)
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 50
        self.assertEqual(self.req("ad", "post", "/api/school/logo", data={"file": (io.BytesIO(png), "x.png")}, content_type="multipart/form-data").status_code, 200)

    def test_zz_document_types(self):
        # the six document types of the 'Document type' selector (runs after test_full_flow has loaded units and school settings)
        tp = self.req("t1", "get", "/api/topics?grade=7&learning_area=Mathematics").json; self.assertEqual(len(tp), 18)
        fid = next(t["id"] for t in tp if t["name"] == "Factors")
        base = {"grade": "7", "learning_area": "Mathematics", "term": 1, "year": 2027, "class_name": "7 Blue", "teacher": "Mwalimu X"}
        made = {}
        for typ, extra in (("scheme", {}), ("lesson_plan", {"sub_strand_id": fid, "lesson": 5}), ("assignment", {"sub_strand_ids": [fid]}),
                           ("assessment", {"sub_strand_ids": [fid]}), ("records", {}), ("journal", {})):
            r = self.req("t1", "post", "/api/create", json=dict(base, type=typ, **extra)); self.assertEqual(r.status_code, 200, (typ, r.data)); made[typ] = r.json["id"]
        a = self.req("t1", "get", f"/api/documents/{made['assignment']}").json
        self.assertEqual(a["kind"], "assignment"); self.assertEqual(a["content"]["meta"]["teacher"], "Teacher One"); self.assertTrue(a["status"].startswith("DRAFT"))
        self.assertEqual(len([k for k in a["content"]["parts"] if k.startswith("Tasks")]), 1)
        self.assertEqual(len(a["content"]["parts"]["Tasks (one per lesson of the sub-strand)"]), 7)       # one task per official lesson
        self.assertEqual(self.req("t1", "get", f"/api/documents/{made['assessment']}").json["content"]["scope"], "topic")
        jr = self.req("t1", "get", f"/api/documents/{made['journal']}").json["content"]
        sc2 = self.req("t1", "get", f"/api/documents/{made['scheme']}").json["content"]; self.assertEqual(len(jr["rows"]), len([r for r in sc2["rows"] if r.get("_unit_id")])); self.assertTrue(all(r["what_went_well"] == r["challenges"] == "" for r in jr["rows"]))   # reflection stays blank
        # official data not editable
        a["content"]["rubric"] = [{"indicator": "forged"}]; jr["rows"][0]["substrand"] = "HACK"
        self.assertEqual(self.req("t1", "put", f"/api/documents/{made['assignment']}", json={"content": a["content"]}).status_code, 200)
        self.assertNotEqual(self.req("t1", "get", f"/api/documents/{made['assignment']}").json["content"]["rubric"], [{"indicator": "forged"}])
        self.req("t1", "put", f"/api/documents/{made['journal']}", json={"content": jr}); self.assertNotEqual(self.req("t1", "get", f"/api/documents/{made['journal']}").json["content"]["rows"][0]["substrand"], "HACK")
        # the lesson plan landed on the requested lesson; scheme reused (not duplicated)
        lp5 = self.req("t1", "get", f"/api/documents/{made['lesson_plan']}").json["content"]["meta"]; self.assertEqual(lp5["unit_seq"], 5)
        self.assertEqual(len([d for d in self.req("t1", "get", "/api/documents").json if d["kind"] == "scheme"]), 2)       # the first scheme + the one made above
        for typ in ("assignment", "assessment", "journal", "records"):
            for fmt, magic in (("docx", b"PK"), ("pdf", b"%PDF")):
                r = self.req("t1", "get", f"/api/documents/{made[typ]}/export?format={fmt}"); self.assertEqual(r.status_code, 200, (typ, fmt)); self.assertTrue(r.data.startswith(magic))
        self.assertEqual(self.req("t1", "post", "/api/create", json=dict(base, type="assignment", sub_strand_ids=[])).status_code, 422)


if __name__ == "__main__":
    unittest.main(verbosity=2)
