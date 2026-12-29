"""No sign-in of our own: identity comes from NEXUS (signed token, trusted headers/URL, or open mode)."""
import os, sys, time, tempfile, shutil, unittest
os.environ["NEXUS_CALENDAR_AUTOSYNC"] = "0"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def make(**env):
    for k in ("NEXUS_CBC_OPEN", "NEXUS_TRUST_HEADERS", "NEXUS_SSO_SECRET", "NEXUS_CBC_BASE"): os.environ.pop(k, None)
    os.environ.update(env)
    import importlib
    from nexus_cbc import auth, web
    importlib.reload(auth); importlib.reload(web)
    tmp = tempfile.mkdtemp(); return web.create_app(db_path=os.path.join(tmp, "a.sqlite"), data_dir=tmp, testing=True).test_client(), auth


class Open(unittest.TestCase):
    def test_open_mode_needs_no_login(self):
        c, _ = make()
        r = c.get("/api/me"); self.assertEqual(r.status_code, 200); self.assertTrue(r.json["name"])
        self.assertIn("Cache-Control", c.get("/").headers); self.assertNotIn("Sign in", c.get("/").get_data(as_text=True))

    def test_name_from_nexus_is_used(self):
        c, _ = make()
        r = c.get("/api/me", headers={"X-Nexus-User-Id": "u9", "X-Nexus-User-Name": "Jane%20Wanjiru", "X-Nexus-School-Id": "S1", "X-Nexus-Role": "teacher"})
        self.assertEqual((r.json["name"], r.json["role"]), ("Jane Wanjiru", "teacher"))

    def test_schools_stay_apart(self):
        c, _ = make()
        a = c.get("/api/me", headers={"X-Nexus-User-Id": "u1", "X-Nexus-School-Id": "A", "X-Nexus-Role": "admin"}).json
        b = c.get("/api/me", headers={"X-Nexus-User-Id": "u1", "X-Nexus-School-Id": "B", "X-Nexus-Role": "admin"}).json
        self.assertNotEqual(a["school"], b["school"])

    def test_teacher_cannot_reach_admin_pages(self):
        c, _ = make(); h = {"X-Nexus-User-Id": "t1", "X-Nexus-School-Id": "A", "X-Nexus-Role": "teacher"}
        self.assertEqual(c.get("/api/users", headers=h).status_code, 403)

    def test_prefix_is_injected(self):
        c, _ = make(); html = c.get("/", headers={"X-Forwarded-Prefix": "/cbc-records"}).get_data(as_text=True)
        self.assertIn('"/cbc-records/static/app.js"', html); self.assertIn('window.NEXUS_BASE="/cbc-records"', html)

    def test_prefix_not_stripped_by_host(self):
        c, _ = make(NEXUS_CBC_BASE="/cbc-records")
        self.assertEqual(c.get("/cbc-records/api/health").status_code, 200); self.assertEqual(c.get("/api/health").status_code, 200)


class Closed(unittest.TestCase):
    def test_signed_token_required_when_secret_set(self):
        c, auth = make(NEXUS_SSO_SECRET="s3cret")
        self.assertEqual(c.get("/api/me").status_code, 401)
        self.assertEqual(c.get("/api/me", headers={"X-Nexus-User-Id": "x"}).status_code, 401)           # unsigned identity is ignored
        tok = auth.sign({"school_id": "A", "user_id": "t1", "name": "Teacher One", "role": "teacher", "exp": int(time.time()) + 60}, "s3cret")
        r = c.get("/api/me", headers={"X-Nexus-Token": tok}); self.assertEqual((r.status_code, r.json["name"]), (200, "Teacher One"))
        bad = auth.sign({"school_id": "A", "user_id": "t1", "role": "admin", "exp": int(time.time()) + 60}, "wrong")
        self.assertEqual(c.get("/api/me", headers={"X-Nexus-Token": bad}).status_code, 401)
        old = auth.sign({"school_id": "A", "user_id": "t1", "role": "admin", "exp": int(time.time()) - 5}, "s3cret")
        self.assertEqual(c.get("/api/me", headers={"X-Nexus-Token": old}).status_code, 401)

    def test_trusted_headers_only_when_enabled(self):
        c, _ = make(NEXUS_TRUST_HEADERS="1")
        self.assertEqual(c.get("/api/me").status_code, 401)
        self.assertEqual(c.get("/api/me", headers={"X-Nexus-User-Id": "t1", "X-Nexus-School-Id": "A"}).status_code, 200)


if __name__ == "__main__": unittest.main()
