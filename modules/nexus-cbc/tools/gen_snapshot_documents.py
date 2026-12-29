"""Pre-generate real documents (scheme, weekly lesson plans wk1, assignment, assessment, journal) for every active grade/learning-area family."""
import sys, os, json, shutil, tempfile, time, sqlite3
sys.path.insert(0, "/home/claude/nexus")
shard, nshards = int(sys.argv[1]), int(sys.argv[2]); limit = int(sys.argv[3]) if len(sys.argv) > 3 else 10**6
from nexus_cbc.web import create_app
from nexus_cbc import db, auth, levels
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "a.sqlite"); shutil.copy(sys.argv[4] if len(sys.argv) > 4 else "/tmp/all_base.sqlite", dbp)
app = create_app(db_path=dbp, data_dir=tmp, testing=True); c = app.test_client()
con = db.connect(dbp)
for uid, nm, role in [("cur", "Curriculum Admin", "curriculum_admin"), ("t1", "Teacher One", "teacher"), ("ad", "School Admin", "admin")]:
    auth.create_user(con, "A", uid, nm, role, "pass1234", school_name="School A")
fams = [dict(r) for r in con.execute("SELECT id,grade,learning_area FROM curriculum_document WHERE is_active=1 ORDER BY id")]
con.close()
tok = {u: c.post("/api/login", json={"school_id": "A", "user_id": u, "password": "pass1234"}).json["token"] for u in ("cur", "t1", "ad")}
def req(who, m, p, **kw):
    kw.setdefault("headers", {})["Authorization"] = "Bearer " + tok[who]; return getattr(c, m)(p, **kw)
req("ad", "put", "/api/school", json={"name": "School A", "settings": {"year": 2027, "classes": []}})
fams = [f for f in fams if levels.is_active(f["grade"], f["learning_area"])]
fams = [f for i, f in enumerate(fams) if i % nshards == shard][:limit]
for f in fams:
    key = f"{f['grade']}|{f['learning_area']}"; out = {"grade": f["grade"], "area": f["learning_area"], "doc": f["id"]}
    fn = f"/tmp/allgen/{f['grade']}_{f['learning_area'].replace(' ','_').replace('/','_')}.json"
    if os.path.exists(fn): continue
    t0 = time.time()
    try:
        r = req("cur", "post", f"/api/curriculum/{f['id']}/generate-units", json={})
        if r.status_code != 200: raise RuntimeError("units: " + r.data[:150].decode())
        g, a = f["grade"], f["learning_area"]
        req("ad", "put", "/api/allocations", json={"grade": g, "learning_area": a, "lessons_per_week": 5, "source": "timetable"})
        base = dict(grade=g, learning_area=a, term=1, year=2027)
        def doc(i): return req("t1", "get", f"/api/documents/{i}").json["content"]
        pv = req("t1", "post", "/api/scheme/preview", json=dict(base, lessons_per_week=5))
        out["coverage"] = pv.json.get("coverage")
        r = req("t1", "post", "/api/scheme", json=dict(base, lessons_per_week=5, confirm_shortfall=True))
        if r.status_code != 200: raise RuntimeError("scheme: " + r.data[:200].decode())
        sid = r.json["id"]; out["scheme"] = doc(sid)
        w = req("t1", "post", "/api/lesson-plan/weekly", json={"scheme": sid, "week": "1"})
        out["weekly"] = [doc(i) for i in w.json.get("plans", [])] if w.status_code == 200 else []
        if w.status_code != 200: out["weekly_error"] = w.data[:150].decode()
        tp = req("t1", "get", f"/api/topics?grade={g}&learning_area={a}").json
        if tp:
            for kind, n, nm, ids in (("assignment", 6, "assignment6", [tp[0]["id"]]), ("assessment", 8, "assessment", [t["id"] for t in tp[:3]])):
                rr = req("t1", "post", "/api/paper", json=dict(base, kind=kind, sub_strand_ids=ids, n_questions=n, total_marks=20 if kind == "assignment" else 40, type="Written exercise" if kind == "assignment" else "End-of-strand assessment", difficulty="Mixed", duration="1 hour"))
                if rr.status_code == 200: out[nm] = doc(rr.json["id"])
                else: out[nm + "_error"] = rr.data[:150].decode()
        jr = req("t1", "post", "/api/journal/entry", json=dict(base, entry_type="Weekly Professional Reflection", scheme=sid, week="2", notes={}))
        if jr.status_code == 200: out["journal"] = doc(jr.json["id"])
        else: out["journal_error"] = jr.data[:150].decode()
        out["status"] = "ok"
    except Exception as e:
        out["status"] = "error"; out["error"] = str(e)[:300]
    out["secs"] = round(time.time() - t0, 1)
    json.dump(out, open(fn, "w"), default=str)
    print(key, out["status"], out["secs"], flush=True)
