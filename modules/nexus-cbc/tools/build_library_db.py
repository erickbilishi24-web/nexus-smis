"""Build a ready-to-use curriculum library: copy a database that holds ingested KICD designs and generate the teachable units for every active design.
usage: python tools/build_library_db.py SOURCE.sqlite OUT.sqlite"""
import sys, os, shutil, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["NEXUS_CALENDAR_AUTOSYNC"] = "0"; os.environ["NEXUS_CBC_OPEN"] = "1"
from nexus_cbc.web import create_app
from nexus_cbc import db, levels
src, out = sys.argv[1], sys.argv[2]; shutil.copy(src, out)
app = create_app(db_path=out, data_dir=tempfile.mkdtemp(), testing=True); c = app.test_client(); con = db.connect(out)
ids = [(r["id"], r["grade"], r["learning_area"]) for r in con.execute("SELECT id,grade,learning_area FROM curriculum_document WHERE is_active=1 ORDER BY id")]
ok = bad = 0
for i, g, a in ids:
    if not levels.is_active(g, a): continue
    r = c.post(f"/api/curriculum/{i}/generate-units", json={})
    if r.status_code == 200: ok += 1
    else: bad += 1; print("skipped", g, a, r.data[:90])
con.execute("DELETE FROM app_user"); con.execute("DELETE FROM document") if con.execute("SELECT name FROM sqlite_master WHERE name='document'").fetchone() else None
con.commit(); con.execute("VACUUM"); print("units generated for", ok, "designs;", bad, "without usable lesson counts ->", out)
