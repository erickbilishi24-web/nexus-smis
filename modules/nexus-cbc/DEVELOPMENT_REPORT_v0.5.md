# NEXUS CBC Professional Records Engine - v0.5 development report

Upgrade of the existing module (no new application). All earlier data and workflows are preserved; database changes are additive migrations that mark existing curricula as active version 1.

## 1. What already existed (v0.4)
KICD design extraction (PDF/ZIP) with the trainable pattern engine; teachable-unit breakdown equal to the official lesson count; Scheme of Work, Lesson Plan, notes, records of work, journal, progress records; DOCX/PDF export; approval workflow; school isolation; SSO; REST API; Docker.

## 2. What was upgraded
| Spec part | Change |
|---|---|
| A Dashboard | Single "SELECT DOCUMENT TO GENERATE" dropdown (5 options); fields change per document; year/term/grade/area/class/version are dropdowns or auto-filled; only grades/areas with curriculum are offered. |
| B Scheme | Weeks, half-term week, lessons/week; allocation resolved timetable > configuration > admin adjustment, never invented (teachers cannot override; missing allocation is reported); half-term row shaded and untaught; pre-generation coverage check (capacity, official lessons, units, shortfall); shortfall needs explicit confirmation and never drops content; surplus becomes revision/assessment rows; ten-column layout unchanged; terms continue from where the previous term ended. |
| C Lesson plan | "SELECT LESSON PLAN TYPE": Single or Weekly. Both are created from a saved scheme row (content must match). Weekly = one separate plan per scheduled lesson, preview, edit, regenerate one lesson, export one or all (ZIP). |
| D Assignment / E Assessment | Types, strand/sub-strand/unit selection, question count, difficulty (and distribution), total marks (always summed exactly), dates, duration, instructions. Learner paper and teacher material (marking scheme, guidance, rubric, checklist, competency matrix, feedback guide) are separate exports. Marking scheme is generated from the same question objects, then validated. |
| F Journal | Six entry types; every section labelled scheme / teacher-provided / AI suggestion / blank; nothing about events, results or challenges is invented; teacher edits then approves. |
| G Knowledge base | Relational tables as authority, FTS5 index per design, retrieval hard-filtered to one grade + learning area + active version, page traceability. **No vector index** (see limitations). |
| H Curriculum management | Grade > Learning area tree with version, upload/train dates, status, counts; UPDATE per design (validate, grade/area confirmation, existing vs proposed, wrong-file rejection, identical-file detection, ZIP mapped per file); new version stored inactive; version history, restore, affected-records list. |
| I TRAIN MODEL | Real job with 9 stages, stats, detailed log, "TRAINING COMPLETED" only when every stage passed, activation only after validation, previous version kept, duplicate-job guard, needs-input state when lesson counts are missing, incremental or full global refresh. |
| J Safeguards | Role permissions (curriculum_admin; admin only if `NEXUS_ADMIN_CAN_UPDATE_CURRICULUM=1`; per-user editor grant); background jobs; school isolation; generation only from the active version of the selected grade+area; existing records keep their original version reference. |
| Teacher name | Taken from the login, forced server-side on every document, not editable, and stamped in the header of every exported DOCX/PDF page. |

## 3. New components
`allocation.py`, `papers.py`, `trainer.py`, `render/papers_doc.py`, `static/records.js` (dashboard, editors, timetable), `static/curriculum.js` (management screen), `tests/test_v05.py`. Extended: `db.py`, `ingest.py`, `curriculum.py`, `schedule.py`, `service.py`, `web.py`, `render/scheme.py`.

## 4. Database changes (additive)
New tables: `lesson_allocation`, `term_calendar`, `train_job`, `curriculum_editor`, `retrieval_cache`, virtual table `curriculum_fts`. New `curriculum_document` columns: family_key, version_no, is_active, file_path, uploaded_by/at, trained_at, train_status, supersedes, changes, index_version.

## 5. New endpoints
`/api/scheme/preview`, `/api/schemes`, `/api/scheme/<id>/weeks`, `/api/lesson-plan/weekly[/<id>]`, `/api/documents/<id>/regenerate-lesson`, `/api/paper`, `/api/paper/options`, `/api/journal/entry`, `/api/allocation(s)`, `/api/calendar`, `/api/curriculum/tree|<id>/versions|update/analyze|update/confirm|<id>/train|<id>/restore|<id>/affected|refresh|search|editors`, `/api/train/<job>`.

## 6. Testing performed
- `tests.test_module` 28, `tests.test_api` 7, `tests.test_learn` 7, `tests.test_v05` 17 - all pass.
- `test_v05` covers acceptance tests 1-10: 12-week x 5 scheme with half-term break and term continuation; different allocation (Kiswahili, 4/week) through UPDATE then TRAIN; capacity shortfall (409, needs confirmation); allocation missing / teacher cannot override; single and weekly plans (ZIP, regenerate, break week rejected, cross-school 403); assignment/assessment mark totals and separate exports; journal no-fabrication and labelling; UPDATE keeps old version; TRAIN stages and activation; failed training does not activate; busy-job refusal; incremental refresh; editor grant; cross-curriculum retrieval; teacher name on every document kind; edit guards for papers and journal.
- Browser run (headless Chrome against a seeded server): login; all five document types generated from the dashboard; coverage panel; weekly plans page; curriculum tree; TRAIN MODEL reached "TRAINING COMPLETED"; versions dialog; UPDATE with a wrong file correctly rejected.
- The UI was exercised by an automated script on the happy paths; it was not given a manual visual review across screen sizes.

## 7. Known limitations (honest)
- LLM-backed paths (unit enrichment, lesson text, `LLMPaper`) are written but **untested against a live model** (no API key here). Without a key, questions and marking points are derived from the curriculum text; marking points are criteria, not model answers.
- No semantic/vector index; search is full-text (FTS5).
- TRAIN MODEL re-parses, rebuilds units and re-indexes the selected design; it does not retrain the layout models on each click.
- Kiswahili lesson counts (`Vipindi n`) are not linked to sub-strands and Grade 4 PHE parses weakly; administrators set counts via the lesson-count tool, which TRAIN MODEL prompts for.
- Weekly-plan dates are suggested consecutive weekdays and editable.
- Grade 12 is supported structurally but no Grade 12 designs were supplied; nothing is fabricated for it.
- Tests need `data/in/GRADE.7.MATHEMATICS.pdf` (not in the zip).
- Change the default `NEXUS_CBC_SECRET` before production.

## v0.5.1 addendum: cover-based identification and library audit

- `nexus_cbc/identify.py` reads grade, learning area and edition year from each design's own first pages (OCR for scanned covers). File names are only a cross-check or fallback.
- Edition policy: the newest edition is the active design; older editions are kept inactive (train_status `older_edition`). Ties go to the lower library number.
- Mislabelled files found and fixed: 070 (Grade 1 Indigenous Languages), 071 (Grade 2 Indigenous Languages), 114 (Pre-Technical Studies), 118 (Physical Education and Sports).
- Full library audit: `docs/LIBRARY_AUDIT.md` (regenerate with `tools/library_audit.py`).
- Known gaps: numbering gaps 053, 068, 072-075, 081-082, 092-095, 098, 115; 096 is only a 12-page addendum; Mathematics Grades 1-5 and all Grade 12 designs are not in any upload.
- The attached Grade 7 Mathematics PDF has text identical to library file 013 (re-saved copy, not a new edition).

## v0.5.2: lesson development steps
- Each of the four steps now carries one learner-centred practical activity set in a Kenyan context (`nexus_cbc/learn/activities.py`). Place-value units get worked examples (e.g. the digit 5 in Ksh 46,500) whose answers are computed, so they are always right.
- Core competency, value, PCI and link to other learning areas are woven into the steps, using the design's own wording. The separate "Integration" section is no longer printed (layout change authorised by the user).
- Line counts per step are unchanged. Examples are suggestions for the teacher, not official curriculum text.
- v0.5.2: lesson plan DATE and TIME are left blank for the teacher (no dates/times asked or suggested).
- v0.5.2: grade selector grouped by school level; learning areas limited to the selected grade's level.

## v0.5.2: learning areas in force from 2024
`nexus_cbc/levels.py` holds the rationalised learning areas per school level (PP: 5 activities; Lower Primary: 7; Upper Primary: 8; Junior School: 9 plus optional languages; Senior School: core + pathway subjects) and the areas retired by the rationalisation. `/api/catalogue` serves the list; `/api/availability` no longer offers retired areas. Designs stay in the library. Sources: KICD rationalisation tables (nac.knec.ac.ke KICD senior-school presentation) and KICD design pages.
- Pre-Primary: `nexus_cbc/pp_split.py` stores each PP1/PP2 design as its five learning activities (Language, Mathematical, Creative, Environmental, Religious Education), distributing strands by name. Re-ingest existing Pre-Primary designs to apply. Language Activities carries no lesson counts in the design, so the administrator sets them.
- `tools/gen_snapshot_documents.py` pre-generates a scheme, week-1 lesson plans, assignment, assessment and journal for every active grade/learning area (used for the static test page). Run: 133 families, 92 generated; 33 designs have no usable lesson counts; 8 were blocked by the engine's quality checks (listed on the test page).

## v0.5.3 addendum - equal term distribution, live term calendar, learning resources

**Equal distribution over the three terms.** `schedule.shares()` shares the design's teachable units over Terms 1-3 in proportion to each term's teaching lessons (weeks minus half-term, times lessons per week), in curriculum order, never beyond a term's capacity. Each term's spare lessons become revision/assessment rows. Example, Grade 7 Mathematics (5 lessons/week): 53 / 57 / 40 units over capacities of 60 / 65 / 45. Applies to the scheme of work and, through it, to the weekly lesson plans and other records.

**Term calendar is looked up, not hard-coded** (`nexus_cbc/termcal.py`). Order of authority: the school's own calendar, then the official calendar stored in the database (synced from the sources in `NEXUS_CALENDAR_SOURCES`, default education.go.ke, or a circular pasted by an administrator via `POST /api/calendar/sync`), then a projection from the latest official year (flagged "projected"), then the built-in 2026 seed. Weeks and half-term weeks are derived from the dates. The engine re-checks when a year is missing or the last check is over 7 days old; offline it keeps what it has. `NEXUS_CALENDAR_AUTOSYNC=0` disables the automatic check. The 2026 seed is from the Ministry of Education circular of 9 Oct 2025: Term I 13 weeks, Term II 14 weeks, Term III 9 weeks, half-terms 25 Feb-1 Mar and 24-28 Jun. This sandbox cannot reach education.go.ke, so live fetching was not exercised here; pasted-circular sync is tested.

**Learning Resources column.** Resources now come from the design in this order: the sub-strand's row of the appendix (all KICD layouts incl. strand-level tables and un-numbered appendix headings), resources written inside the sub-strand pages (Pre-Primary), the area-wide list matched to the unit, resources named in the learning experiences, and finally the learner's textbook and exercise books. Web addresses and page furniture are stripped. Result on the full library: 0 blank of 4,308 scheme rows (was ~82% blank). 1,515 of 3,956 sub-strands carry an explicit appendix/inline resource list; the rest use the later steps, which are drawn from the same design text. Kiswahili designs (appendix in Swahili, inline) fall back to the later steps.

Not changed: 33 designs still have no usable lesson counts and 8 are blocked by quality checks (see v0.5.2).
