# Infusing the module into NEXUS

The module is a self-contained service (own database, login, API and UI). NEXUS can use it in three ways; pick any combination.

## 1. Run it
```
cp .env.example .env   # fill in secrets
docker compose up -d --build         # http://server:8080
docker compose exec cbc python manage.py create-user SCH001 curr "Curriculum Admin" curriculum_admin
```
(or `pip install -r requirements.txt && python run.py`; LibreOffice must be installed for PDF export).

## 2. Embed in a NEXUS page (iframe + single sign-on)
1. Set the same `NEXUS_SSO_SECRET` in NEXUS and in `.env`; set `NEXUS_EMBED_ORIGINS` to the NEXUS origin.
2. NEXUS creates a short-lived signed token for the logged-in user and opens `https://cbc.example/?embed=1&sso=<token>`.
   Users and schools are created automatically on first visit. Roles: `teacher`, `admin` (school administrator), `curriculum_admin` (national curriculum owner – uploads designs and approves units).

Token format: `base64url(JSON) + "." + base64url(HMAC-SHA256(secret, base64url(JSON)))`, JSON = `{"school_id","school_name","user_id","name","role","exp"}` (`exp` = unix seconds, keep it ≤ 5 minutes).

PHP
```php
$p = rtrim(strtr(base64_encode(json_encode(['school_id'=>$sid,'school_name'=>$sname,'user_id'=>$uid,'name'=>$name,'role'=>'teacher','exp'=>time()+300])),'+/','-_'),'=');
$s = rtrim(strtr(base64_encode(hash_hmac('sha256',$p,$secret,true)),'+/','-_'),'=');
$url = "https://cbc.example/?embed=1&sso=$p.$s";
```
Node
```js
const b=x=>Buffer.from(x).toString('base64url'); const p=b(JSON.stringify({school_id,school_name,user_id,name,role:'teacher',exp:Math.floor(Date.now()/1000)+300}));
const url=`https://cbc.example/?embed=1&sso=${p}.${require('crypto').createHmac('sha256',secret).update(p).digest('base64url')}`;
```
Python: `from nexus_cbc import auth; auth.sign({...}, secret)`.

## 3. Call it from NEXUS (REST)
Authenticate with `POST /api/sso {token}` or `POST /api/login`, then send `Authorization: Bearer <token>`.
| Purpose | Call |
|---|---|
| What can be generated | `GET /api/availability` |
| School calendar/classes/logo | `GET/PUT /api/school`, `POST /api/school/logo` |
| Any document type (one call, matches the Document-type selector) | `POST /api/create {type: scheme\|lesson_plan\|assignment\|assessment\|records\|journal, grade, learning_area, term, year, class_name, teacher, sub_strand_ids:[..], lesson}`; topics for the selector: `GET /api/topics?grade=&learning_area=` |
| Scheme of Work | `POST /api/scheme {grade, learning_area, term, year, class_name}` |
| Lesson plan / notes / assessment / progress | `POST /api/lesson-plan|notes|assessment|progress {scheme, row}` |
| Records of work / full set | `POST /api/records {scheme}`, `POST /api/full-set {scheme}` (job) |
| Edit, approve, history, export | `PUT /api/documents/<id>`, `POST …/approve`, `GET …/history`, `GET …/export?format=docx|pdf` |
| Curriculum ZIP (curriculum_admin) | `POST /api/curriculum/ingest` (job), `POST /api/curriculum/<id>/generate-units` (job), `POST …/approve-units`; poll `GET /api/jobs/<id>` |

## Data NEXUS can provide instead of the Settings screen
School name, logo, term teaching weeks, class names, roll, venue, lesson time and learner lists are read from `PUT /api/school` – push them from the NEXUS database (e.g. nightly or on change) so teachers type nothing.
Replacing the SQLite file with PostgreSQL only needs `db.py` (plain SQL, no vendor features beyond `INSERT OR REPLACE`/`ON CONFLICT`).


## v0.5 additions
- Unified dashboard (five document types), weekly/single lesson plans, assignments, assessments, journal entries.
- Lessons per week come from **Timetable & calendar** (admins) - teachers cannot override; set allocation before generating schemes.
- Curriculum management: UPDATE (new inactive version) then TRAIN MODEL (activates only on success); restore from version history.
- Curriculum rights: `curriculum_admin`; admins only with `NEXUS_ADMIN_CAN_UPDATE_CURRICULUM=1`; per-user grant via `/api/curriculum/editors`.
- The teacher name always comes from the login. See `DEVELOPMENT_REPORT_v0.5.md`.

## v0.6 - no sign-in of our own (identity comes from NEXUS)

The module has **no login screen**. Whoever is signed in to NEXUS AI is the user here. Nothing else is needed to open it.

Identity is read in this order (first match wins):
1. A session token this module issued (kept for the legacy API/tests).
2. A **signed host token** - `X-Nexus-Token` header or `?sso=` in the link - HMAC-signed with `NEXUS_SSO_SECRET`:
   `{school_id, school_name, user_id, name, role, exp}` (see `auth.sign`).
3. **Identity headers or link parameters** (`X-Nexus-User-Id`, `X-Nexus-User-Name`, `X-Nexus-School-Id`, `X-Nexus-School-Name`, `X-Nexus-Role`; or `?user=&name=&school=&school_name=&role=`). Accepted when `NEXUS_TRUST_HEADERS=1` (NEXUS or a gateway in front sets them) or in open mode.
4. **Open mode** - when none of `NEXUS_SSO_SECRET` / `NEXUS_TRUST_HEADERS` is set: no credentials at all; a default user (`NEXUS_OPEN_USER`, `NEXUS_OPEN_NAME`, `NEXUS_OPEN_SCHOOL`, `NEXUS_OPEN_SCHOOL_NAME`, `NEXUS_OPEN_ROLE`, default curriculum_admin) is used unless NEXUS passes someone. `NEXUS_CBC_OPEN=0` switches open mode off; `=1` forces it on.

Users and schools are created on first visit and kept in step with NEXUS (name, role). The teacher's name printed on documents is the NEXUS display name. Host roles are normalised: principal/headteacher/school_admin/... -> admin, curriculum -> curriculum_admin, anything else -> teacher (never admin by default). Each school still sees only its own records.

**Production:** open mode trusts whoever can reach the URL. Put the module behind NEXUS (internal network or gateway) and set either `NEXUS_SSO_SECRET` (recommended) or `NEXUS_TRUST_HEADERS=1` behind a gateway that strips client-supplied `X-Nexus-*` headers. Change `NEXUS_CBC_SECRET`.

**Mounting:** `wsgi.py` exposes `application`. Under a prefix: `DispatcherMiddleware` (see wsgi.py) or a proxy with `X-Forwarded-Prefix` / `NEXUS_CBC_BASE=/cbc-records`. All page, script and API paths follow the prefix. Embedding in an iframe is allowed in open mode; otherwise list the host in `NEXUS_EMBED_ORIGINS`.

Link from NEXUS (open or trusted-header deployments): `/cbc-records/?user=T123&name=Mary%20Achieng&school=SCH001&school_name=Example%20School&role=teacher`.
With a signed token: `/cbc-records/?sso=<token>`.

**Ready to run:** the package ships `data/nexus_cbc.sqlite`, a curriculum library built from the KICD designs (133 designs ingested, teachable units generated, no schools or users). Start it with `python run.py` (or `gunicorn wsgi:application`) and open it from NEXUS - nothing to upload or sign in to. The only thing a school still enters is its weekly lesson allocation per learning area (Timetable & calendar), because the engine never assumes it.
