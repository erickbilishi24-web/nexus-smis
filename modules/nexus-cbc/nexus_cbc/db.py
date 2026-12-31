import sqlite3, json, os, datetime as dt
from . import config

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS curriculum_document(
  id INTEGER PRIMARY KEY, file_name TEXT, zip_member TEXT, sha256 TEXT UNIQUE, grade TEXT, learning_area TEXT,
  curriculum_version TEXT, pages INTEGER, status TEXT, issues TEXT, ingested_at TEXT);
CREATE TABLE IF NOT EXISTS strand(
  id INTEGER PRIMARY KEY, doc_id INTEGER REFERENCES curriculum_document(id) ON DELETE CASCADE,
  number TEXT, name TEXT, UNIQUE(doc_id, number));
CREATE TABLE IF NOT EXISTS sub_strand(
  id INTEGER PRIMARY KEY, doc_id INTEGER REFERENCES curriculum_document(id) ON DELETE CASCADE,
  strand_id INTEGER REFERENCES strand(id) ON DELETE CASCADE, code TEXT, name TEXT, raw_name TEXT,
  suggested_lessons INTEGER, allocated_lessons INTEGER, lessons_source TEXT, pdf_page_start INTEGER, pdf_page_end INTEGER, printed_page_start TEXT,
  competencies TEXT, values_ TEXT, pcis TEXT, links TEXT, assessment_methods TEXT, resources TEXT,
  non_formal TEXT, UNIQUE(doc_id, code));
CREATE TABLE IF NOT EXISTS slo(
  id INTEGER PRIMARY KEY, sub_strand_id INTEGER REFERENCES sub_strand(id) ON DELETE CASCADE,
  letter TEXT, text TEXT, raw_text TEXT, kind TEXT, pdf_page INTEGER, UNIQUE(sub_strand_id, letter));
CREATE TABLE IF NOT EXISTS experience(
  id INTEGER PRIMARY KEY, sub_strand_id INTEGER REFERENCES sub_strand(id) ON DELETE CASCADE,
  idx INTEGER, text TEXT, raw_text TEXT, UNIQUE(sub_strand_id, idx));
CREATE TABLE IF NOT EXISTS kiq(
  id INTEGER PRIMARY KEY, sub_strand_id INTEGER REFERENCES sub_strand(id) ON DELETE CASCADE,
  idx INTEGER, text TEXT, UNIQUE(sub_strand_id, idx));
CREATE TABLE IF NOT EXISTS rubric_row(
  id INTEGER PRIMARY KEY, doc_id INTEGER REFERENCES curriculum_document(id) ON DELETE CASCADE,
  strand_id INTEGER, after_sub_strand_id INTEGER, indicator TEXT, exceeds TEXT, meets TEXT,
  approaches TEXT, below TEXT, pdf_page INTEGER);
CREATE TABLE IF NOT EXISTS review_flag(
  id INTEGER PRIMARY KEY, doc_id INTEGER, sub_strand_id INTEGER, severity TEXT, code TEXT, message TEXT,
  pdf_page INTEGER, resolved INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS teachable_unit(
  id INTEGER PRIMARY KEY, sub_strand_id INTEGER REFERENCES sub_strand(id) ON DELETE CASCADE,
  seq INTEGER, title TEXT, detail TEXT, status TEXT, generator TEXT, confidence REAL,
  created_at TEXT, approved_by TEXT, approved_at TEXT, UNIQUE(sub_strand_id, seq));
CREATE TABLE IF NOT EXISTS unit_slo(unit_id INTEGER REFERENCES teachable_unit(id) ON DELETE CASCADE, slo_id INTEGER, basis TEXT);
CREATE TABLE IF NOT EXISTS unit_experience(unit_id INTEGER REFERENCES teachable_unit(id) ON DELETE CASCADE, experience_id INTEGER, basis TEXT);
CREATE TABLE IF NOT EXISTS unit_kiq(unit_id INTEGER REFERENCES teachable_unit(id) ON DELETE CASCADE, kiq_id INTEGER);
CREATE TABLE IF NOT EXISTS document(
  id INTEGER PRIMARY KEY, school_id TEXT NOT NULL, kind TEXT NOT NULL, owner TEXT NOT NULL,
  year INTEGER, term INTEGER, sub_strand_id INTEGER, unit_id INTEGER, parent_id INTEGER, title TEXT,
  status TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, content TEXT NOT NULL,
  created_at TEXT, updated_at TEXT, approved_by TEXT, approved_at TEXT);
CREATE TABLE IF NOT EXISTS document_history(
  id INTEGER PRIMARY KEY, document_id INTEGER REFERENCES document(id) ON DELETE CASCADE, version INTEGER,
  action TEXT, actor TEXT, content TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS school(id TEXT PRIMARY KEY, name TEXT, logo_path TEXT, settings TEXT);
CREATE TABLE IF NOT EXISTS app_user(id TEXT NOT NULL, school_id TEXT NOT NULL, name TEXT, role TEXT NOT NULL, pw_hash TEXT, active INTEGER DEFAULT 1, PRIMARY KEY(school_id,id));
CREATE TABLE IF NOT EXISTS job(id INTEGER PRIMARY KEY, kind TEXT, status TEXT, progress TEXT, result TEXT, created_by TEXT, created_at TEXT, finished_at TEXT);
CREATE INDEX IF NOT EXISTS ix_doc_school ON document(school_id, kind, owner);
-- v0.5: lesson allocation, term calendar, curriculum versions, training jobs, retrieval index
CREATE TABLE IF NOT EXISTS lesson_allocation(
  scope TEXT NOT NULL,                 -- school id, or '*' for the authorised national/default configuration
  grade TEXT NOT NULL, learning_area TEXT NOT NULL, lessons_per_week INTEGER NOT NULL,
  source TEXT NOT NULL,                -- timetable | config | admin
  set_by TEXT, updated_at TEXT, PRIMARY KEY(scope, grade, learning_area, source));
CREATE TABLE IF NOT EXISTS official_term_calendar(
  year INTEGER, term INTEGER, opens TEXT, closes TEXT, weeks INTEGER, half_start TEXT, half_end TEXT, source TEXT, origin TEXT, fetched_at TEXT,
  PRIMARY KEY(year,term));
CREATE TABLE IF NOT EXISTS calendar_check(id INTEGER PRIMARY KEY, checked_at TEXT, found TEXT, errors TEXT);
CREATE TABLE IF NOT EXISTS term_calendar(
  school_id TEXT NOT NULL, year INTEGER NOT NULL, term INTEGER NOT NULL, weeks INTEGER NOT NULL, half_term_week INTEGER,
  set_by TEXT, updated_at TEXT, PRIMARY KEY(school_id, year, term));
CREATE TABLE IF NOT EXISTS train_job(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL, status TEXT NOT NULL,   -- queued | running | completed | failed | needs_input
  stage TEXT, stage_no INTEGER, stages TEXT, stats TEXT, log TEXT, error TEXT, created_by TEXT, created_at TEXT, finished_at TEXT);
CREATE TABLE IF NOT EXISTS curriculum_editor(user_id TEXT NOT NULL, school_id TEXT NOT NULL, granted_by TEXT, granted_at TEXT, PRIMARY KEY(user_id, school_id));
CREATE TABLE IF NOT EXISTS retrieval_cache(key TEXT PRIMARY KEY, family TEXT, value TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS curriculum_change_log(
  id INTEGER PRIMARY KEY, doc_id INTEGER, action TEXT NOT NULL, actor TEXT, detail TEXT, created_at TEXT NOT NULL);
"""

NEW_COLUMNS = {
    "curriculum_document": [("family_key", "TEXT"), ("version_no", "INTEGER DEFAULT 1"), ("is_active", "INTEGER DEFAULT 1"), ("file_path", "TEXT"),
                            ("uploaded_by", "TEXT"), ("uploaded_at", "TEXT"), ("trained_at", "TEXT"), ("train_status", "TEXT"), ("supersedes", "INTEGER"),
                            ("changes", "TEXT"), ("index_version", "INTEGER DEFAULT 0"), ("edition", "INTEGER"), ("cover_notes", "TEXT"), ("area_resources", "TEXT"),
                            ("weekly_lessons", "INTEGER"), ("teaching_weeks", "INTEGER"), ("needs_review", "INTEGER DEFAULT 0"), ("review_reasons", "TEXT")],
    "sub_strand": [("allocated_lessons", "INTEGER"), ("lessons_source", "TEXT")],
}
INDEX_VERSION = 1

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

def connect(path=None):
    path = path or config.DB_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL"); con.executescript(SCHEMA)
    migrate(con)
    return con


def _fam(grade, area): return f"{str(grade or '').strip()}|{(area or '').strip().lower()}"


def migrate(con):
    """Additive only: never drops or rewrites existing curriculum, documents, users or settings."""
    for table, cols in NEW_COLUMNS.items():
        have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
        for name, typ in cols:
            if name in have: continue
            try:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
            except sqlite3.OperationalError as exc:
                # Multiple Gunicorn workers can inspect the same pre-migration
                # schema before one of them adds a column.  The losing worker
                # may safely continue when SQLite reports that exact race.
                if "duplicate column name" not in str(exc).lower():
                    raise
    try: con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS curriculum_fts USING fts5(text, doc_id UNINDEXED, sub_strand_id UNINDEXED, kind UNINDEXED, family UNINDEXED, tokenize='unicode61')")
    except sqlite3.OperationalError: pass            # FTS5 unavailable: retrieval falls back to LIKE
    # existing rows: give them a family and treat the newest per family as the active, trained version (legacy behaviour preserved)
    rows = con.execute("SELECT id,grade,learning_area FROM curriculum_document WHERE family_key IS NULL").fetchall()
    for r in rows: con.execute("UPDATE curriculum_document SET family_key=? WHERE id=?", (_fam(r["grade"], r["learning_area"]), r["id"]))
    if rows:
        for f in {r["family_key"] for r in con.execute("SELECT family_key FROM curriculum_document")}:
            ids = [r["id"] for r in con.execute("SELECT id FROM curriculum_document WHERE family_key=? ORDER BY id", (f,))]
            for n, i in enumerate(ids, 1):
                con.execute("UPDATE curriculum_document SET version_no=?, is_active=?, train_status=COALESCE(train_status,'legacy') WHERE id=?", (n, 1 if i == ids[-1] else 0, i))
    con.commit()

def j(x): return json.dumps(x, ensure_ascii=False)
def unj(x): return json.loads(x) if x else None
