"""Stand-alone web application (REST API + browser UI). Run: python run.py   |   gunicorn 'nexus_cbc.web:create_app()'"""
import os, json, threading, tempfile, shutil, re, traceback
from functools import wraps
from flask import Flask, request, jsonify, send_file, send_from_directory, g, abort
from . import db, auth, ingest, curriculum, units, service, schedule, content as K, school as S, providers, config, allocation, papers, trainer, levels, termcal, provisional

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("NEXUS_CBC_DATA", "data")


def create_app(db_path=None, data_dir=None, testing=False):
    data_dir = data_dir or DATA
    db_path = db_path or os.environ.get("NEXUS_CBC_DB") or os.path.join(data_dir, "nexus_cbc.sqlite")
    os.makedirs(os.path.join(data_dir, "exports"), exist_ok=True); os.makedirs(os.path.join(data_dir, "logos"), exist_ok=True)
    reviewed = os.environ.get("NEXUS_REVIEWED_DIR", os.path.join(os.path.dirname(HERE), "data", "reviewed"))
    app = Flask(__name__, static_folder=os.path.join(HERE, "static"), static_url_path="/static")
    app.config.update(MAX_CONTENT_LENGTH=800 * 1024 * 1024, TESTING=testing)
    bootstrap = db.connect(db_path)
    package = os.environ.get("NEXUS_AI_PROVISIONAL_PACKAGE") or os.path.join(data_dir, "ai_provisional_curriculum.json")
    if not os.path.exists(package):
        package = os.path.join(os.path.dirname(HERE), "data", "ai_provisional_curriculum.json")
    provisional.seed(bootstrap, package)
    bootstrap.close()
    embed_origins = os.environ.get("NEXUS_EMBED_ORIGINS", "*" if auth.open_mode() else "")        # e.g. "https://nexus.example.com" (space separated)

    def con():
        if "con" not in g: g.con = db.connect(db_path)
        return g.con

    @app.teardown_appcontext
    def _close(_):
        c = g.pop("con", None)
        if c: c.close()

    @app.after_request
    def headers(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["Content-Security-Policy"] = f"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'self' {embed_origins}"
        return r

    # ---------------------------------------------------------------- helpers
    def current():
        # Integrated mode accepts only the short-lived HMAC identity injected by
        # the NEXUS host proxy. Browser passwords, bearer tokens, query tokens,
        # and client-supplied identity headers are never accepted here.
        token = request.headers.get("X-Nexus-Token", "")
        if not token or not auth.SSO_SECRET:
            abort(401)
        payload = auth.verify(token, auth.SSO_SECRET)
        if not payload or not payload.get("school_id") or not payload.get("user_id"):
            abort(401)
        school_id, user_id, name, role = auth.provision(
            con(), payload.get("school_id"), payload.get("school_name"),
            payload.get("user_id"), payload.get("name"), payload.get("role")
        )
        g.host_timetable_allocation = payload.get("timetable_allocation")
        return service.User(user_id, school_id, role, name)

    def need(*roles):
        def deco(f):
            @wraps(f)
            def w(*a, **k):
                u = current()
                if roles and u.role not in roles: abort(403)
                g.user = u
                return f(*a, **k)
            return w
        return deco

    def cur_rights(u):
        """UPDATE/TRAIN are Super Admin operations; the host maps Super Admin to admin or curriculum_admin."""
        return u.role in ("curriculum_admin", "admin")

    def need_cur(f):
        @wraps(f)
        def w(*a, **k):
            u = current(); g.user = u
            if not cur_rights(u): abort(403)
            return f(*a, **k)
        return w

    @app.errorhandler(service.PermissionDenied)
    def _pd(e): return jsonify(error=str(e)), 403

    @app.errorhandler(LookupError)
    def _lk(e): return jsonify(error=str(e)), 404

    @app.errorhandler(ValueError)
    def _ve(e): return jsonify(error=str(e)), 422

    @app.errorhandler(401)
    def _401(e): return jsonify(error="sign in required"), 401

    @app.errorhandler(403)
    def _403(e): return jsonify(error="not allowed for your role"), 403

    def school_row(sid):
        r = con().execute("SELECT * FROM school WHERE id=?", (sid,)).fetchone()
        d = dict(r); d["settings"] = json.loads(d["settings"] or "{}"); return d

    def school_ctx(user, class_name=None):
        r = school_row(user.school_id); st = r["settings"]
        cls = next((c for c in st.get("classes", []) if c["name"] == class_name), None) or (st.get("classes") or [{}])[0] if st.get("classes") else {}
        if class_name and not cls.get("name") == class_name: cls = {"name": class_name}
        return S.SchoolContext(school_id=user.school_id, school_name=r["name"] or "", logo_path=r["logo_path"], teacher_name=user.name, teacher_id=user.id,
                               class_name=cls.get("name", class_name or ""), roll=cls.get("roll"), venue=cls.get("venue", ""), lessons_per_week=int(st.get("lessons_per_week", 5)),
                               year=int(st.get("year", 0) or 0), term_teaching_weeks={int(k): v for k, v in (st.get("term_teaching_weeks") or {}).items()},
                               lesson_time=cls.get("lesson_time", ""), learners=cls.get("learners", []))

    # ---------------------------------------------------------------- jobs (long-running work)
    def run_job(kind, user, fn):
        c = con(); jid = c.execute("INSERT INTO job(kind,status,progress,created_by,created_at) VALUES(?,?,?,?,?)", (kind, "running", "", user.id, db.now())).lastrowid; c.commit()

        def work():
            cc = db.connect(db_path)
            try:
                res = fn(cc)
                cc.execute("UPDATE job SET status='done',result=?,finished_at=? WHERE id=?", (json.dumps(res, default=str), db.now(), jid))
            except Exception as e:
                cc.execute("UPDATE job SET status='failed',result=?,finished_at=? WHERE id=?", (json.dumps({"error": str(e)[:500], "trace": traceback.format_exc()[-800:]}), db.now(), jid))
            cc.commit(); cc.close()
        if app.config["TESTING"]: work()
        else: threading.Thread(target=work, daemon=True).start()
        return jid

    # ---------------------------------------------------------------- UI + session
    @app.get("/")
    def index():
        base = (request.headers.get("X-Forwarded-Prefix") or request.script_root or os.environ.get("NEXUS_CBC_BASE", "")).rstrip("/")
        html = open(os.path.join(app.static_folder, "index.html"), encoding="utf-8").read().replace('"/static/', f'"{base}/static/')
        html = html.replace("<body>", f'<body><script>window.NEXUS_BASE={json.dumps(base)};</script>', 1)
        r = app.response_class(html, mimetype="text/html"); r.headers["Cache-Control"] = "no-store"; return r

    @app.get("/api/health")
    @need()
    def health(): return jsonify(ok=True, ai_enabled=providers.llm_available(), sso_enabled=bool(auth.SSO_SECRET), layout=config.DEFAULT_SCHEME_LAYOUT)

    @app.get("/api/me")
    @need()
    def me():
        u = g.user; r = school_row(u.school_id)
        return jsonify(id=u.id, name=u.name, role=u.role, school_id=u.school_id, school=r["name"], ai_enabled=providers.llm_available(), can_manage_curriculum=cur_rights(u), can_configure_allocation=u.role in ("admin", "curriculum_admin"))

    # ---------------------------------------------------------------- school settings
    @app.get("/api/school")
    @need()
    def get_school():
        r = school_row(g.user.school_id); return jsonify(name=r["name"], has_logo=bool(r["logo_path"]), settings=r["settings"])

    @app.put("/api/school")
    @need("admin", "curriculum_admin")
    def put_school():
        b = request.get_json(force=True); r = school_row(g.user.school_id)
        st = b.get("settings", r["settings"])
        for c in st.get("classes", []):
            c["roll"] = int(c["roll"]) if str(c.get("roll", "")).strip().isdigit() else None
        con().execute("UPDATE school SET name=?,settings=? WHERE id=?", (b.get("name", r["name"]), json.dumps(st), g.user.school_id)); con().commit()
        return jsonify(ok=True)

    @app.post("/api/school/logo")
    @need("admin", "curriculum_admin")
    def logo():
        f = request.files.get("file")
        if not f or not re.search(r"\.(png|jpe?g)$", f.filename or "", re.I): return jsonify(error="upload a PNG or JPG"), 422
        raw = f.read()
        if len(raw) > 2 * 1024 * 1024: return jsonify(error="logo must be under 2 MB"), 422
        if not (raw[:8] == b"\x89PNG\r\n\x1a\n" or raw[:3] == b"\xff\xd8\xff"): return jsonify(error="not a valid image"), 422
        p = os.path.join(data_dir, "logos", re.sub(r"[^A-Za-z0-9_-]", "_", g.user.school_id) + ".img")
        open(p, "wb").write(raw)
        con().execute("UPDATE school SET logo_path=? WHERE id=?", (p, g.user.school_id)); con().commit(); return jsonify(ok=True)

    @app.get("/api/school/logo")
    @need()
    def get_logo():
        r = school_row(g.user.school_id)
        if not r["logo_path"] or not os.path.exists(r["logo_path"]): abort(404)
        return send_file(r["logo_path"], mimetype="image/png")

    @app.get("/api/users")
    @need("admin", "curriculum_admin")
    def users():
        return jsonify([dict(r) for r in con().execute("SELECT id,name,role,active FROM app_user WHERE school_id=?", (g.user.school_id,))])

    @app.post("/api/users")
    @need("admin", "curriculum_admin")
    def add_user():
        b = request.get_json(force=True)
        if b.get("role") not in ("teacher", "admin"): return jsonify(error="role must be teacher or admin"), 422
        if not b.get("id") or not b.get("name"): return jsonify(error="id and name required"), 422
        auth.create_user(con(), g.user.school_id, b["id"], b["name"], b["role"], b.get("password") or None); return jsonify(ok=True)

    # ---------------------------------------------------------------- curriculum (shared; curriculum_admin writes, everyone reads)
    @app.post("/api/curriculum/ingest")
    @need("curriculum_admin")
    def ingest_zip():
        f = request.files.get("file")
        if not f: return jsonify(error="attach a .zip or .pdf"), 422
        tmp = tempfile.mkdtemp(prefix="up_"); name = re.sub(r"[^A-Za-z0-9._-]", "_", f.filename or "upload.zip"); path = os.path.join(tmp, name); f.save(path)
        out = os.path.join(data_dir, "reports"); os.makedirs(out, exist_ok=True)
        def fn(cc):
            try: return ingest.ingest(path, cc, report_dir=out, store_dir=os.path.join(data_dir, "curriculum_files"))
            finally: shutil.rmtree(tmp, ignore_errors=True)
        return jsonify(job=run_job("ingest", g.user, fn))

    @app.get("/api/jobs/<int:jid>")
    @need()
    def job(jid):
        r = con().execute("SELECT * FROM job WHERE id=?", (jid,)).fetchone()
        if not r: abort(404)
        d = dict(r); d["result"] = json.loads(d["result"]) if d["result"] else None; return jsonify(d)

    @app.get("/api/curriculum")
    @need()
    def cur_list():
        rows = []
        for d in curriculum.list_documents(con()):
            st = con().execute("""SELECT COUNT(*) n, SUM(suggested_lessons) l, SUM(allocated_lessons) al, SUM(suggested_lessons IS NULL AND allocated_lessons IS NULL) missing FROM sub_strand WHERE doc_id=?""", (d["id"],)).fetchone()
            un = con().execute("""SELECT COUNT(*) n, SUM(t.status='APPROVED') a FROM teachable_unit t JOIN sub_strand s ON s.id=t.sub_strand_id WHERE s.doc_id=?""", (d["id"],)).fetchone()
            fl = con().execute("SELECT COUNT(*) FROM review_flag WHERE doc_id=? AND severity IN ('error','warning') AND resolved=0", (d["id"],)).fetchone()[0]
            d.update(sub_strands=st["n"], official_lessons=st["l"], allocated_lessons=st["al"] or 0, lessons_missing=st["missing"] or 0,
                     lessons_note="Lessons allocated by the school (not stated in the KICD design)" if st["al"] else None,
                     units=un["n"], units_approved=un["a"] or 0, open_flags=fl); rows.append(d)
        return jsonify(rows)

    @app.get("/api/curriculum/<int:doc>/substrands")
    @need()
    def cur_subs(doc):
        out = []
        for c in curriculum.sub_strands(con(), doc):
            us = curriculum.units(con(), c["id"])
            out.append({"id": c["id"], "code": c["code"], "name": c["name"], "strand": c["strand_name"], "lessons": c["lessons"], "official_lessons": c["official_lessons"], "allocated_lessons": c.get("allocated_lessons"), "lessons_source": c.get("lessons_source"), "lessons_note": c.get("lessons_note"), "units": len(us),
                        "status": (us[0]["status"] if us else "NONE"), "generator": (us[0]["generator"] if us else None), "pdf_page": c["pdf_page_start"], "printed_page": c["printed_page_start"]})
        return jsonify(out)

    @app.post("/api/curriculum/<int:doc>/lessons")
    @need("admin", "curriculum_admin")
    def cur_lessons(doc):
        """body: {"sub_strand_id": n, "lessons": k}  or  {"distribute_total": N} for every sub-strand without a stated count."""
        b = request.get_json(force=True)
        try:
            if "distribute_total" in b: return jsonify(allocated=service.distribute_lessons(con(), doc, b["distribute_total"], g.user.id))
            return jsonify(lessons=service.set_lessons(con(), int(b["sub_strand_id"]), b["lessons"], g.user.id))
        except ValueError as e: return jsonify(error=str(e)), 400

    @app.get("/api/curriculum/<int:doc>/flags")
    @need("curriculum_admin")
    def flags(doc):
        return jsonify([dict(r) for r in con().execute("SELECT id,sub_strand_id,severity,code,message,pdf_page,resolved FROM review_flag WHERE doc_id=? AND severity!='info' ORDER BY id", (doc,))])

    @app.get("/api/substrand/<int:sid>")
    @need()
    def sub_detail(sid):
        c = curriculum.context(con(), sid)
        us = curriculum.units(con(), sid)
        for u in us: u["links"] = units.unit_links(con(), u["id"])
        c["units_list"] = us; c.pop("rubric", None)
        return jsonify(c)

    @app.post("/api/curriculum/<int:doc>/generate-units")
    @need("curriculum_admin")
    def gen_units(doc):
        replace = bool((request.get_json(silent=True) or {}).get("replace"))
        def fn(cc):
            rep = service.generate_units(cc, doc, providers.unit_provider(reviewed), replace=replace, fallback=units.HeuristicProvider())
            curriculum.index_document(cc, doc)                       # knowledge index follows the units
            d = cc.execute("SELECT grade,learning_area FROM curriculum_document WHERE id=?", (doc,)).fetchone()
            return {"coverage": rep, "markdown": service.coverage_report_md(rep, d["grade"], d["learning_area"])}
        return jsonify(job=run_job("units", g.user, fn))

    @app.get("/api/substrand/<int:sid>/coverage")
    @need()
    def sub_cov(sid):
        c = curriculum.context(con(), sid); us = curriculum.units(con(), sid)
        if not us: raise LookupError("no units")
        mapped = [{"seq": u["seq"], "title": u["title"], "slo_letters": [s["letter"] for s in units.unit_links(con(), u["id"])["slo_rows"]],
                   "exp_idx": [e["idx"] for e in units.unit_links(con(), u["id"])["exp"]], "kiq_idx": [k["idx"] for k in units.unit_links(con(), u["id"])["kiq"]],
                   "outcomes": u["detail"]["outcomes"]} for u in us]
        return jsonify(units.coverage(c, mapped))

    @app.put("/api/substrand/<int:sid>/units")
    @need("curriculum_admin")
    def edit_units(sid):
        """Reviewer edits (titles/outcomes/mapping). Revalidated before saving; saved units return to DRAFT."""
        b = request.get_json(force=True); c = curriculum.context(con(), sid)
        for u in b["units"]: u.setdefault("exp_basis", "reviewed"); u.setdefault("stage", ""); u.setdefault("enum", None)
        units.store(con(), c, b["units"], "reviewer-edit:" + g.user.id, 0.95, replace=True)
        return jsonify(ok=True)

    @app.post("/api/substrand/<int:sid>/regenerate")
    @need("curriculum_admin")
    def regen(sid):
        c = curriculum.context(con(), sid)
        p = providers.ChainProvider([units.LLMProvider(), units.HeuristicProvider()] if providers.llm_available() else [units.HeuristicProvider()])
        us = p.generate(c); units.store(con(), c, us, p.name, p.confidence, replace=True); return jsonify(ok=True, generator=p.name)

    @app.post("/api/substrand/<int:sid>/approve-units")
    @need("curriculum_admin")
    def approve_u(sid):
        units.approve_units(con(), sid, g.user.id); return jsonify(ok=True)

    @app.post("/api/curriculum/<int:doc>/approve-units")
    @need("curriculum_admin")
    def approve_all(doc):
        for c in curriculum.sub_strands(con(), doc): units.approve_units(con(), c["id"], g.user.id)
        return jsonify(ok=True)

    # ---------------------------------------------------------------- documents
    def doc_summary(d): return {k: d[k] for k in ("id", "kind", "title", "status", "version", "owner", "term", "year", "updated_at", "parent_id")}

    @app.get("/api/documents")
    @need()
    def docs():
        return jsonify(service.list_documents(con(), g.user, request.args.get("kind")))

    @app.get("/api/documents/<int:did>")
    @need()
    def doc_get(did):
        d = service.get_document(con(), g.user, did); out = doc_summary(d); out["content"] = d["content"]; return jsonify(out)

    @app.put("/api/documents/<int:did>")
    @need()
    def doc_put(did):
        b = request.get_json(force=True); old = service.get_document(con(), g.user, did)["content"]
        new = b["content"]
        # guard: curriculum-linked internals cannot be altered by editing
        if old["kind"] == "scheme":
            if len(new["rows"]) != len(old["rows"]): return jsonify(error="rows cannot be added or removed (they map to approved teachable units)"), 422
            for o, n in zip(old["rows"], new["rows"]):
                for k in o:
                    if k.startswith("_"): n[k] = o[k]
        new["kind"] = old["kind"]
        if "rubric" in old: new["rubric"] = old["rubric"]                      # official indicators are not editable
        if old["kind"] == "lesson_plan_week": return jsonify(error="a weekly package is not edited directly; edit or regenerate each lesson plan"), 422
        if old.get("scope") == "paper":                       # marks, unit links and the teacher-only marking scheme structure are fixed; wording is editable
            P, O = new.get("paper") or {}, old["paper"]
            if len(P.get("questions", [])) != len(O["questions"]): return jsonify(error="questions cannot be added or removed here; regenerate the paper instead"), 422
            for o, q in zip(O["questions"], P["questions"]):
                for k in o:
                    if k != "text": q[k] = o[k]
            new["paper"]["title"] = O["title"]
            T, OT = new.get("teacher") or {}, old["teacher"]; new["teacher"] = dict(OT)
            for oq, q in zip(OT["marking_scheme"], T.get("marking_scheme", [])):
                if len(q.get("criteria", [])) == len(oq["criteria"]):
                    for oc, cr in zip(oq["criteria"], q["criteria"]): oc["point"] = cr.get("point", oc["point"])
            for k in ("meta",): new.setdefault(k, old[k])
            for k in old:
                if k not in ("paper", "teacher", "meta") : new[k] = old[k]
        if old.get("scope") == "entry":                       # planned / scheme-derived lines and AI suggestions stay locked; only teacher-written sections change
            if len(new.get("sections", [])) != len(old["sections"]): return jsonify(error="sections cannot be added or removed"), 422
            for o, n in zip(old["sections"], new["sections"]):
                n["heading"] = o["heading"]
                if o["source"] in ("scheme", "scheme+teacher", "ai_suggestion"): n["lines"], n["source"] = o["lines"], o["source"]
                else: n["source"] = "teacher" if [x for x in n.get("lines", []) if x.strip()] else "blank"
        if old["kind"] == "journal" and old.get("scope") != "entry":
            if len(new["rows"]) != len(old["rows"]): return jsonify(error="rows cannot be added or removed"), 422
            for o, n in zip(old["rows"], new["rows"]):
                for k in ("wk", "lsn", "substrand", "lesson_taught"): n[k] = o[k]
        meta = dict(old["meta"])
        for k in ("date", "time", "venue", "roll", "week", "class_name", "textbook_ref"):
            if k in (new.get("meta") or {}): meta[k] = new["meta"][k]
        new["meta"] = meta
        if old["kind"] == "lesson_plan":                      # official inquiry questions and title cannot be rewritten in the editor
            new["lesson"]["kiq"] = old["lesson"]["kiq"]; new["lesson"]["title"] = old["lesson"]["title"]
        return jsonify(version=service.edit_document(con(), g.user, did, new, b.get("note", "edited")))

    @app.post("/api/documents/<int:did>/approve")
    @need()
    def doc_approve(did): return jsonify(status=service.approve_document(con(), g.user, did))

    @app.get("/api/documents/<int:did>/history")
    @need()
    def doc_hist(did): return jsonify(service.history(con(), g.user, did))

    @app.get("/api/documents/<int:did>/export")
    @need()
    def doc_export(did):
        fmt = request.args.get("format", "docx")
        if fmt not in ("docx", "pdf"): abort(400)
        out = os.path.join(data_dir, "exports", g.user.school_id.replace("/", "_"))
        p = service.export(con(), g.user, did, out, fmt, request.args.get("layout"), request.args.get("part", "learner"))
        return send_file(p, as_attachment=True, download_name=os.path.basename(p))

    @app.post("/api/documents/<int:did>/regenerate")
    @need()
    def doc_regen(did):
        sec = (request.get_json(force=True) or {}).get("section", "")
        v = service.regenerate_section(con(), g.user, school_ctx(g.user), did, sec, providers.lesson_llm()); return jsonify(version=v)

    @app.get("/api/catalogue")
    @need()
    def catalogue_():
        """Learning areas in force from 2024 for every school level (old, merged areas are not listed)."""
        return jsonify(levels.catalogue())

    @app.get("/api/availability")
    @need()
    def avail():
        """Which grade/learning-area combinations can generate documents (have stored units)."""
        by_key = {}
        for d in curriculum.list_documents(con()):
            n = con().execute("SELECT COUNT(*) FROM teachable_unit t JOIN sub_strand s ON s.id=t.sub_strand_id WHERE s.doc_id=?", (d["id"],)).fetchone()[0]
            grade = provisional._grade(d["grade"]); area = provisional._area(d["learning_area"], grade)
            if not n or not levels.is_active(grade, area): continue
            item = {"grade": grade, "learning_area": area, "version": d["curriculum_version"], "version_no": d["version_no"], "doc_id": d["id"], "provisional": d.get("train_status") == "AI_PROVISIONAL", "source_status": d.get("train_status") or "legacy"}
            key = (grade, area.lower())
            current = by_key.get(key)
            if current is None or (current["provisional"] and not item["provisional"]): by_key[key] = item
        return jsonify(list(by_key.values()))

    def scheme_args(b, sc):
        """Resolve the weekly allocation from the school timetable/configuration - never assumed. Teachers cannot override it."""
        grade, area = b["grade"], b["learning_area"]; src = None
        host = getattr(g, "host_timetable_allocation", None)
        try:
            al = host if host and str(host.get("grade")) == str(grade) and str(host.get("learning_area", "")).strip().lower() == str(area).strip().lower() else allocation.resolve(con(), g.user.school_id, grade, area)
            lpw, src = al["lessons_per_week"], al["source"]
        except allocation.AllocationMissing:
            if b.get("lessons_per_week") and g.user.role != "teacher": lpw, src = int(b["lessons_per_week"]), f"entered by {g.user.name or g.user.id}"
            else: raise
        if b.get("lessons_per_week") and g.user.role != "teacher" and int(b["lessons_per_week"]) != lpw:
            lpw, src = int(b["lessons_per_week"]), f"adjusted by {g.user.name or g.user.id}"
        wk = int(b.get("weeks") or 0); ht = b.get("half_term_week"); ht = int(ht) if ht not in (None, "", 0, "0") else None
        if not wk:                                                  # not chosen: take the term from the up-to-date calendar (school's own, else Ministry)
            t = termcal.effective(con(), g.user.school_id, int(b.get("year") or sc.year or __import__("datetime").date.today().year))[int(b["term"])]
            wk, ht = t["weeks"], (ht or t["half_term_week"])
        if ht and not 1 <= ht <= wk: raise ValueError("the half-term week must be one of the term's weeks")
        return dict(weeks=wk, half_term=ht, lessons_per_week=lpw, teach_in_half_term=bool(b.get("teach_in_half_term")), allocation_source=src)

    @app.post("/api/scheme/preview")
    @need()
    def scheme_preview():
        b = request.get_json(force=True); sc = school_ctx(g.user, b.get("class_name"))
        if b.get("year"): sc.year = int(b["year"])
        try:
            a = scheme_args(b, sc)
            cov, doc, _ = service.scheme_preview(con(), sc, b["grade"], b["learning_area"], int(b["term"]), a["weeks"], a["half_term"], a["lessons_per_week"], a["teach_in_half_term"], sc.year)
        except allocation.AllocationMissing as e: return jsonify(error=str(e), code="allocation_missing"), 422
        return jsonify(coverage=cov, allocation_source=a["allocation_source"], curriculum={"id": doc["id"], "version_no": doc["version_no"], "file": doc["file_name"]})

    @app.post("/api/scheme")
    @need()
    def mk_scheme():
        b = request.get_json(force=True)
        sc = school_ctx(g.user, b.get("class_name"))
        if b.get("year"): sc.year = int(b["year"])
        if not sc.year: return jsonify(error="set the academic year (Settings or the form)"), 422
        try:
            a = scheme_args(b, sc)                   # weeks / half-term default to the up-to-date term calendar; units are shared equally over the 3 terms
            did = service.generate_scheme(con(), g.user, sc, b["grade"], b["learning_area"], int(b["term"]), approved_only=bool(b.get("approved_only")), confirm_shortfall=bool(b.get("confirm_shortfall")), **a)
        except allocation.AllocationMissing as e: return jsonify(error=str(e), code="allocation_missing"), 422
        except schedule.CoverageWarning as e: return jsonify(error=str(e), code="coverage_warning", coverage=e.coverage), 409
        return jsonify(id=did)

    @app.get("/api/schemes")
    @need()
    def my_schemes():
        out = []
        for d in service.list_documents(con(), g.user, "scheme"):
            m = service.get_document(con(), g.user, d["id"])["content"]["meta"]
            if request.args.get("grade") and str(m["grade"]) != request.args["grade"]: continue
            if request.args.get("learning_area") and m["learning_area"].lower() != request.args["learning_area"].lower(): continue
            if request.args.get("term") and str(m["term"]) != request.args["term"]: continue
            if request.args.get("year") and str(m["year"]) != request.args["year"]: continue
            out.append({"id": d["id"], "title": d["title"], "status": d["status"], "class_name": m.get("class_name", ""), "term": m["term"], "year": m["year"], "curriculum_version": m.get("curriculum_version_no")})
        return jsonify(out)

    @app.get("/api/scheme/<int:sid>/weeks")
    @need()
    def scheme_weeks(sid):
        """Weeks and lessons of a saved scheme - fills the Week / Lesson Number selectors."""
        s = service.get_document(con(), g.user, sid); wk = None; weeks = {}
        for i, r in enumerate(s["content"]["rows"]):
            if r.get("wk"): wk = r["wk"]
            if r.get("_break"): weeks.setdefault(str(wk), {"week": str(wk), "break": True, "lessons": []}); continue
            weeks.setdefault(str(wk), {"week": str(wk), "break": False, "lessons": []})["lessons"].append({"row": i, "lsn": r["lsn"], "substrand": r["substrand"], "title": r.get("_unit_title", ""), "taught_slot": bool(r.get("_unit_id"))})
        return jsonify(list(weeks.values()))

    @app.post("/api/lesson-plan/weekly")
    @need()
    def weekly_plans():
        b = request.get_json(force=True); sc = school_ctx(g.user); u = g.user
        sc.class_name = service.get_document(con(), u, b["scheme"])["content"]["meta"].get("class_name", "")
        r = service.generate_weekly_plans(con(), u, sc, b["scheme"], b["week"], b.get("start_date", ""), b.get("end_date", ""), providers.lesson_llm(), b.get("venue", ""), b.get("start_time", ""), b.get("end_time", ""))
        return jsonify(r)

    @app.post("/api/documents/<int:did>/regenerate-lesson")
    @need()
    def regen_lesson(did):
        return jsonify(version=service.regenerate_lesson(con(), g.user, school_ctx(g.user), did, providers.lesson_llm()))

    @app.get("/api/lesson-plan/weekly/<int:pid>")
    @need()
    def weekly_get(pid):
        d = service.get_document(con(), g.user, pid)
        if d["kind"] != "lesson_plan_week": abort(404)
        return jsonify(package=d["content"]["meta"], plans=[{k: x[k] for k in ("id", "title", "status", "version")} for x in (service.get_document(con(), g.user, i) for i in d["content"]["plans"])])

    @app.post("/api/paper")
    @need()
    def mk_paper():
        b = request.get_json(force=True); sc = school_ctx(g.user, b.get("class_name")); kind = b.get("kind")
        if kind not in ("assignment", "assessment"): return jsonify(error="kind must be assignment or assessment"), 422
        try:
            did = service.generate_paper(con(), g.user, sc, kind, b["grade"], b["learning_area"], int(b.get("term", 1)), b.get("sub_strand_ids") or [], unit_ids=b.get("unit_ids"), ptype=b.get("type", ""),
                                         n_questions=int(b.get("n_questions", 5)), total_marks=int(b.get("total_marks", 20)), difficulty=b.get("difficulty", "Mixed"), distribution=b.get("distribution"),
                                         date=b.get("date", ""), duration=b.get("duration", ""), instructions=b.get("instructions", ""), year=int(b["year"]) if b.get("year") else None,
                                         llm=(papers.LLMPaper(providers._transport()) if providers.llm_available() else None))
        except LookupError as e: return jsonify(error=str(e)), 422
        return jsonify(id=did)

    @app.get("/api/paper/options")
    @need()
    def paper_options(): return jsonify(assignment_types=papers.ASSIGNMENT_TYPES, assessment_types=papers.ASSESSMENT_TYPES, difficulty=papers.DIFFICULTY, journal_types=service.JOURNAL_TYPES)

    @app.post("/api/journal/entry")
    @need()
    def mk_journal_entry():
        b = request.get_json(force=True); sc = school_ctx(g.user, b.get("class_name"))
        did = service.generate_journal_entry(con(), g.user, sc, b.get("entry_type", ""), scheme_doc_id=b.get("scheme"), row_index=b.get("row"), week=b.get("week"), date=b.get("date", ""), date_to=b.get("date_to", ""),
                                             notes=b.get("notes"), class_name=b.get("class_name", ""), grade=b.get("grade"), learning_area=b.get("learning_area"), term=b.get("term"), year=b.get("year"))
        return jsonify(id=did)

    # ---- lesson allocation + term calendar
    @app.get("/api/allocations")
    @need()
    def alloc_list(): return jsonify(allocation.listing(con(), g.user.school_id))

    @app.put("/api/allocations")
    @need("admin", "curriculum_admin")
    def alloc_put():
        b = request.get_json(force=True); src = b.get("source", "timetable")
        if src == "config" and g.user.role != "curriculum_admin": abort(403)
        allocation.set_allocation(con(), "*" if src == "config" else g.user.school_id, b["grade"], b["learning_area"], b["lessons_per_week"], src, g.user.id)
        return jsonify(ok=True)

    @app.get("/api/allocation")
    @need()
    def alloc_one():
        host = getattr(g, "host_timetable_allocation", None)
        if host and str(host.get("grade")) == str(request.args.get("grade", "")) and str(host.get("learning_area", "")).strip().lower() == str(request.args.get("learning_area", "")).strip().lower(): return jsonify(host)
        try: return jsonify(allocation.resolve(con(), g.user.school_id, request.args.get("grade", ""), request.args.get("learning_area", "")))
        except allocation.AllocationMissing as e: return jsonify(missing=True, message=str(e))

    @app.get("/api/calendar")
    @need()
    def cal_get():
        """Term calendar of a year: the school's own entry, else the Ministry of Education calendar (kept up to date automatically)."""
        import datetime
        y = int(request.args.get("year", 0) or 0) or datetime.date.today().year
        return jsonify(termcal.effective(con(), g.user.school_id, y))

    @app.get("/api/calendar/status")
    @need()
    def cal_status():
        import datetime
        y = int(request.args.get("year", 0) or 0) or datetime.date.today().year
        termcal.ensure_fresh(con(), y); off, kind = termcal.official(con(), y)
        return jsonify(year=y, kind=kind, last_checked=termcal.last_check(con()), terms={t: {k: r.get(k) for k in ("opens", "closes", "weeks", "half_start", "half_end", "source", "origin", "fetched_at")} for t, r in off.items()},
                       sources=termcal.SOURCES)

    @app.post("/api/calendar/sync")
    @need("admin", "curriculum_admin")
    def cal_sync():
        """'Check for updated term dates': fetch the Ministry circular; or paste its text ({"text": "..."}) when the server is offline."""
        b = request.get_json(silent=True) or {}
        rep = termcal.sync(con(), texts={"Pasted circular": b["text"]} if b.get("text") else None)
        return jsonify(rep)

    @app.put("/api/calendar")
    @need("admin", "curriculum_admin")
    def cal_put():
        b = request.get_json(force=True); allocation.set_calendar(con(), g.user.school_id, b["year"], b["term"], b["weeks"], b.get("half_term_week"), g.user.id); return jsonify(ok=True)

    # ---- curriculum management: tree, UPDATE, TRAIN MODEL, versions
    staging = os.path.join(data_dir, "staging"); cfiles = os.path.join(data_dir, "curriculum_files")

    @app.get("/api/curriculum/tree")
    @need()
    def cur_tree(): return jsonify(tree=curriculum.tree(con()), can_manage=cur_rights(g.user))

    @app.get("/api/curriculum/<int:doc>/versions")
    @need()
    def cur_versions(doc):
        d = con().execute("SELECT grade,learning_area FROM curriculum_document WHERE id=?", (doc,)).fetchone()
        if not d: abort(404)
        return jsonify(curriculum.versions(con(), d["grade"], d["learning_area"]))

    @app.post("/api/curriculum/update/analyze")
    @need_cur
    def upd_analyze():
        f = request.files.get("file")
        if not f: return jsonify(error="attach a PDF or ZIP"), 422
        tmp = tempfile.mkdtemp(prefix="upd_"); name = re.sub(r"[^A-Za-z0-9._ -]", "_", f.filename or "upload.pdf"); path = os.path.join(tmp, name); f.save(path)
        target = request.form.get("target_doc_id") or None
        def fn(cc):
            try: return trainer.analyze_upload(cc, path, name, staging, target)
            finally: shutil.rmtree(tmp, ignore_errors=True)
        return jsonify(job=run_job("update_analyze", g.user, fn))

    @app.post("/api/curriculum/update/confirm")
    @need_cur
    def upd_confirm():
        b = request.get_json(force=True)
        try: return jsonify(stored=trainer.confirm_upload(con(), b["token"], b.get("selections") or [], g.user.id, cfiles, staging))
        except LookupError as e: return jsonify(error=str(e)), 410

    @app.post("/api/curriculum/<int:doc>/train")
    @need_cur
    def train_doc(doc):
        try: jid = trainer.start_training(con(), doc, g.user.id)
        except trainer.TrainingBusy as e: return jsonify(error=str(e)), 409
        if app.config["TESTING"]: trainer.run_training(db_path, jid, reviewed_dir=reviewed, reparse=True)
        else: trainer.run_async(db_path, jid, reviewed_dir=reviewed, reparse=True)
        return jsonify(job=jid)

    @app.get("/api/train/<int:jid>")
    @need()
    def train_status(jid): return jsonify(trainer.job_status(con(), jid))

    @app.get("/api/curriculum/<int:doc>/train-jobs")
    @need()
    def train_jobs(doc):
        return jsonify([{k: r[k] for k in ("id", "status", "stage", "stage_no", "created_by", "created_at", "finished_at", "error")} for r in con().execute("SELECT * FROM train_job WHERE doc_id=? ORDER BY id DESC LIMIT 20", (doc,))])

    @app.post("/api/curriculum/<int:doc>/restore")
    @need_cur
    def cur_restore(doc): return jsonify(trainer.restore_version(con(), doc, g.user.id))

    @app.get("/api/curriculum/<int:doc>/affected")
    @need_cur
    def cur_affected(doc): return jsonify(trainer.affected_documents(con(), doc))

    @app.post("/api/curriculum/refresh")
    @need_cur
    def cur_refresh():
        b = request.get_json(silent=True) or {}
        jobs = trainer.refresh_all(con(), g.user.id, db_path, full=bool(b.get("full")), reviewed_dir=reviewed, synchronous=app.config["TESTING"])
        return jsonify(jobs=jobs)

    @app.get("/api/curriculum/search")
    @need()
    def cur_search():
        return jsonify(curriculum.search(con(), request.args.get("grade", ""), request.args.get("learning_area", ""), request.args.get("q", "")))

    @app.post("/api/curriculum/editors")
    @need("curriculum_admin")
    def cur_editors():
        b = request.get_json(force=True)
        if b.get("revoke"): con().execute("DELETE FROM curriculum_editor WHERE user_id=? AND school_id=?", (b["user_id"], b.get("school_id", g.user.school_id)))
        else: con().execute("INSERT OR REPLACE INTO curriculum_editor VALUES(?,?,?,?)", (b["user_id"], b.get("school_id", g.user.school_id), g.user.id, db.now()))
        con().commit(); return jsonify(ok=True)

    def per_lesson(kind):
        def f():
            b = request.get_json(force=True); sc = school_ctx(g.user, b.get("class_name"))
            s = service.get_document(con(), g.user, b["scheme"])
            sc.class_name = s["content"]["meta"].get("class_name", sc.class_name)
            r = int(b["row"])
            if kind == "lesson_plan": did = service.generate_lesson_plan(con(), g.user, sc, b["scheme"], r, providers.lesson_llm(), b.get("date", ""), b.get("time", ""), b.get("venue", ""), b.get("start_time", ""), b.get("end_time", ""))
            elif kind == "notes": did = service.generate_notes(con(), g.user, sc, b["scheme"], r, providers.notes_llm())
            elif kind == "assessment": did = service.generate_assessment(con(), g.user, sc, b["scheme"], r)
            else: did = service.generate_progress(con(), g.user, sc, b["scheme"], r)
            return jsonify(id=did)
        return f
    for k in ("lesson_plan", "notes", "assessment", "progress"):
        app.add_url_rule(f"/api/{k.replace('_', '-')}", f"mk_{k}", need()(per_lesson(k)), methods=["POST"])

    @app.post("/api/records")
    @need()
    def mk_records():
        b = request.get_json(force=True); return jsonify(id=service.generate_records(con(), g.user, school_ctx(g.user), b["scheme"]))

    @app.get("/api/topics")
    @need()
    def topics():
        """Sub-strands (topics) of a grade + learning area that have teachable units - fills the Topic / strand selector."""
        grade, area = request.args.get("grade", ""), request.args.get("learning_area", "")
        try: doc = curriculum.find_document(con(), grade, area)
        except Exception: return jsonify([])
        out = []
        for c in curriculum.sub_strands(con(), doc["id"]):
            n = len(curriculum.units(con(), c["id"]))
            if n: out.append({"id": c["id"], "strand": c["strand_name"], "name": c["name"], "lessons": n, "units": [{"id": u["id"], "seq": u["seq"], "title": u["title"]} for u in curriculum.units(con(), c["id"])]})
        return jsonify(out)

    @app.post("/api/create")
    @need()
    def create_any():
        """One entry point matching the 'document type' selector: scheme | lesson_plan | assignment | assessment | records | journal."""
        b = request.get_json(force=True); typ = b.get("type"); sc = school_ctx(g.user, b.get("class_name"))
        if b.get("year"): sc.year = int(b["year"])
        if not sc.year: return jsonify(error="set the academic year"), 422
        term = int(b.get("term", 1)); grade, area = b.get("grade"), b.get("learning_area")
        ids = [int(x) for x in (b.get("sub_strand_ids") or ([b["sub_strand_id"]] if b.get("sub_strand_id") else []))]
        try:
            if typ == "scheme": did = service.generate_scheme(con(), g.user, sc, grade, area, term)
            elif typ == "assignment": did = service.generate_assignment(con(), g.user, sc, ids, term, sc.year)
            elif typ == "assessment": did = service.generate_topic_assessment(con(), g.user, sc, ids, term, sc.year)
            elif typ in ("records", "journal"):
                sid = service.find_or_make_scheme(con(), g.user, sc, grade, area, term)
                did = service.generate_records(con(), g.user, sc, sid) if typ == "records" else service.generate_journal(con(), g.user, sc, sid)
            elif typ == "lesson_plan":
                if len(ids) != 1 or not b.get("lesson"): return jsonify(error="choose one topic and a lesson number"), 422
                sid = service.find_or_make_scheme(con(), g.user, sc, grade, area, term)
                rows = service.get_document(con(), g.user, sid)["content"]["rows"]; lsn = int(b["lesson"])
                us = {u["id"]: u for u in curriculum.units(con(), ids[0])}
                idx = next((i for i, r in enumerate(rows) if r["_substrand_id"] == ids[0] and us[r["_unit_id"]]["seq"] == lsn), None)
                if idx is None: return jsonify(error="that lesson is not scheduled in this term - try another term"), 422
                did = service.generate_lesson_plan(con(), g.user, sc, sid, idx, providers.lesson_llm(), b.get("date", ""), b.get("time", ""))
            else: return jsonify(error="unknown document type"), 422
        except (LookupError, ValueError) as e: return jsonify(error=str(e)), 422
        return jsonify(id=did)

    @app.post("/api/full-set")
    @need()
    def full_set():
        b = request.get_json(force=True); u = g.user; sc = school_ctx(u); sid = b["scheme"]
        def fn(cc):
            return service.generate_full_set(cc, u, sc, sid, providers.lesson_llm())
        return jsonify(job=run_job("full_set", u, fn))

    base_strip = os.environ.get("NEXUS_CBC_BASE", "").rstrip("/")
    if base_strip:                                   # host forwards /cbc-records/... without removing the prefix
        inner = app.wsgi_app
        def _strip(environ, start):
            pth = environ.get("PATH_INFO", "")
            if pth == base_strip or pth.startswith(base_strip + "/"): environ["PATH_INFO"] = pth[len(base_strip):] or "/"
            return inner(environ, start)
        app.wsgi_app = _strip
    return app
