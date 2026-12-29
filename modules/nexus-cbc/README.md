# NEXUS SMIS – CBC Professional Records Generation Module (v0.2 – standalone web module)

Curriculum intelligence engine: KICD curriculum design ZIP -> structured database -> approved teachable units ->
scheme of work, lesson plan, lesson notes, records of work, assessment tools, learner progress record (DOCX / PDF).

## Run as a web app (independent module)
```
pip install -r requirements.txt
NEXUS_CBC_SECRET=<random> python run.py          # http://localhost:8080
python manage.py create-user SCH001 curr "Curriculum Admin" curriculum_admin
python manage.py create-user SCH001 mwalimu "Teacher Name" teacher
```
Or `docker compose up -d --build` (see `.env.example`). Embedding, single sign-on and the REST API for NEXUS are in **INTEGRATION.md**.
Change `NEXUS_CBC_SECRET` before production (the default is for development only).

## Layouts
Default layouts follow the client samples (Grade 4 Maths scheme; Grade 7 Visual Arts lesson plan). `NEXUS_SCHEME_LAYOUT=spec` / `NEXUS_LESSON_LAYOUT=spec` switch to the master-prompt layouts.

## Document types (the 'Document type' selector)
Scheme of Work, Lesson Plan, Assignment, Assessment, Record of Work, Professional Journal (plus Lesson Notes and Learner Progress per lesson).
All are built from the stored curriculum design and the teachable units; reflections, dates taught and remarks are left blank for the teacher.
Assignment and Assessment are generated per topic/sub-strand; Record of Work and Journal per term (they reuse the teacher's scheme for that term/class, or create it).

## Quick start (command line)
```
pip install -r requirements.txt
python -m nexus_cbc.cli ingest curriculum.zip                      # extract, detect problems, load DB, write ingestion report
python -m nexus_cbc.cli generate-units --grade 7 --area Mathematics   # teachable units (once), validation + coverage report
python -m nexus_cbc.cli approve-units  --grade 7 --area Mathematics --by reviewer1
python -m nexus_cbc.cli scheme --school school_demo.json --grade 7 --area Mathematics --term 1
python -m nexus_cbc.cli lesson-plan --school school_demo.json --scheme 1 --row 24
python -m nexus_cbc.cli export --doc 2 --format pdf               # export / approve are explicit actions
python -m unittest tests.test_module                              # 26 engine tests (+ tests/test_api.py, 6 API tests) (needs the Grade 7 PDF at data/in/GRADE.7.MATHEMATICS.pdf)
```

## Components (spec section 28 -> module)
| # | Component | Where |
|---|---|---|
| 1 | Ingestion engine (safe unzip, duplicates, corrupt/unsupported files, report) | `ingest.py` |
| 2 | Extraction & structuring (layout-aware, row-level table parser, symbol repair, review flags) | `extract.py` |
| 3 | Curriculum database (SQLite schema, portable SQL) | `db.py` |
| 4 | Retrieval | `curriculum.py` |
| 5 | Teachable-unit generation (LLM / reviewed-file / heuristic providers) | `units.py` |
| 6 | Teachable-unit validation (exact count, SLO + experience coverage, titles, outcomes) | `units.validate_units / coverage` |
| 7 | Scheme of Work | `schedule.py`, `render/scheme.py`, `service.generate_scheme / validate_scheme` |
| 8 | Lesson plan | `content.py`, `render/lessonplan.py`, `service.generate_lesson_plan` |
| 9–11 | Notes, records of work, assessment tools, learner progress | `content.py`, `render/others.py` |
| 12 | Formatting & export (DOCX native, PDF via LibreOffice) | `render/*`, `service.export` |
| 13 | Approval, drafts, edits, version history, school/teacher isolation | `service.py` |

## Source of truth and traceability
- Original text is stored in `raw_text`; normalised text (e.g. `90°` repaired from `900`) sits beside it; every row keeps PDF page and printed page, document hash and curriculum version.
- Teachable units reference official SLO / experience / KIQ rows (`unit_slo`, `unit_experience`, `unit_kiq`) with a `basis` flag (`ai_mapped`). Derived outcome wording lives only in the unit record.
- Units are generated, validated and stored ONCE; schemes reuse them. `--replace` regenerates.
- Inquiry questions in documents are checked against the official table; invented questions are rejected.

## Layouts (client samples)
- Scheme: ten columns, header row repeats, landscape A4 – follows the supplied Grade 4 scheme. Column order/labels are in `config.SCHEME_LAYOUTS`;
  `NEXUS_SCHEME_LAYOUT=spec` switches to the column order written in the master specification (KIQ after Learning Experiences, "Lesson Learning Outcome").
- Lesson plan: follows the supplied lesson-plan sample (header table, STRAND / SUB STRAND / outcomes / KIQ / resources / organisation / introduction /
  steps / conclusion / extended activities / blank reflection box), with the specification's four named steps and three outcomes.

## Integration points for NEXUS SMIS (not wired – stack not yet known)
- `school.SchoolData`: implement against the NEXUS database (school, logo, staff, class roll, venue, timetable, term weeks, learners).
- `service.User`: map to NEXUS auth/roles (teacher, admin). All service calls are school-scoped; teachers only see their own documents.
- `db.py` schema can be moved to PostgreSQL/MySQL; add `school_id` FKs to the NEXUS tables.
- UI: the service functions (`generate_*`, `edit_document`, `approve_document`, `history`, `export`) are the API surface.

## Known limits (see test report in the delivery message)
- LLM paths (`LLMProvider`, `LLMContent`, `LLMNotes`) are implemented and tested with a stub transport; not yet run against the live API.
- Heuristic lesson content is complete but generic; real worked examples in Lesson Notes need the LLM (offline output is a labelled outline).
- `data/reviewed/7_Mathematics.units.txt` holds the AI-proposed Grade 7 Mathematics units – needs specialist review before approval.
- Only PDF designs are read; Word designs are reported and skipped. Scanned (image-only) PDFs are reported, not OCR-ed.

## Pattern-learning engine
Upload any KICD design (text or scanned PDF, any grade/learning area/language) and the module reads it with trained models, then
generates every document type. See **ENGINE.md** for how it learns, how to retrain (`python -m nexus_cbc.learn.train corpus <zips>`),
how to correct it (`train correct corrections.json`) and its limits.


## v0.5 additions
- Unified dashboard (five document types), weekly/single lesson plans, assignments, assessments, journal entries.
- Lessons per week come from **Timetable & calendar** (admins) - teachers cannot override; set allocation before generating schemes.
- Curriculum management: UPDATE (new inactive version) then TRAIN MODEL (activates only on success); restore from version history.
- Curriculum rights: `curriculum_admin`; admins only with `NEXUS_ADMIN_CAN_UPDATE_CURRICULUM=1`; per-user grant via `/api/curriculum/editors`.
- The teacher name always comes from the login. See `DEVELOPMENT_REPORT_v0.5.md`.

## v0.5.1: cover-based identification
Designs are identified from their own cover pages (`nexus_cbc/identify.py`), not file names. The newest edition becomes active; older ones are kept inactive. See `docs/LIBRARY_AUDIT.md`.

### v0.5.3
Units are shared equally over the three terms; term dates/weeks come from a self-updating calendar service (`termcal.py`, `/api/calendar`, `/api/calendar/status`, `/api/calendar/sync`); the Learning Resources column is filled from the design. See DEVELOPMENT_REPORT_v0.5.md.

### v0.6 - login removed
No sign-in screen. NEXUS supplies the user (signed token, headers/link, or open mode). See INTEGRATION.md "v0.6".
