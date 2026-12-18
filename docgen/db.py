"""SQLite storage: master data, template library, letterheads, generation log, audit."""
from __future__ import annotations

import contextlib
import contextvars
import getpass
import hashlib
import json
import re
import threading
import shutil
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

from . import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, short_name TEXT, type TEXT,
    cin TEXT, llpin TEXT, pan TEXT, tan TEXT, gstin TEXT,
    registered_office TEXT, corporate_office TEXT, email TEXT, phone TEXT, website TEXT,
    incorporation_date TEXT, authorised_capital TEXT, paid_up_capital TEXT,
    roc TEXT, ifsca_reg_no TEXT, letterhead_id INTEGER, notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS persons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, father_name TEXT, din TEXT, pan TEXT, dob TEXT,
    gender TEXT, nationality TEXT, occupation TEXT, address TEXT, email TEXT, mobile TEXT
);
CREATE TABLE IF NOT EXISTS entity_persons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    role TEXT, designation TEXT, appointment_date TEXT, cessation_date TEXT, shareholding TEXT
);
CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    type TEXT, number TEXT, date TEXT, time TEXT, venue TEXT, mode TEXT, chairperson TEXT
);
CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL, category TEXT, doc_type TEXT, tags TEXT,
    status TEXT DEFAULT 'Draft', law_ref TEXT, applies_to TEXT,
    filename_pattern TEXT, current_version INTEGER DEFAULT 1,
    law_review INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS template_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    template_id INTEGER NOT NULL REFERENCES templates(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL, file_path TEXT NOT NULL, notes TEXT,
    approved_by TEXT, approved_on TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    body_text TEXT
);
CREATE TABLE IF NOT EXISTS letterheads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, entity_id INTEGER, file_path TEXT NOT NULL, is_default INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS generated (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    template_id INTEGER, version_no INTEGER, entity_id INTEGER, title TEXT,
    values_json TEXT, layout TEXT, docx_path TEXT, pdf_path TEXT, sha256 TEXT,
    user TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP,
    user TEXT, action TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS packs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, template_ids TEXT
);
"""

def _add_col(table, column, decl):
    """Migration step: add a column only if it is not there yet (safe on old and new databases)."""
    def step(conn):
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    return step


def _steps(*steps):
    """Several small steps applied as one migration."""
    def run(conn):
        for s in steps:
            if callable(s):
                s(conn)
            else:
                for stmt in _split_sql(s):
                    conn.execute(stmt)
    return run


def _split_sql(script: str) -> list[str]:
    return [x.strip() for x in script.split(";") if x.strip()]


def master_norm(name: str) -> str:
    """Comparison key for master values, so 'Board Meetings', 'board  meeting' and 'Board-Meeting' count as
    the same entry: lower case, '&' = 'and', punctuation ignored, simple plurals folded."""
    s = re.sub(r"&", " and ", str(name or "").lower())
    s = re.sub(r"[^a-z0-9]+", " ", s).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in s)


def _seed_masters(conn):
    """v2.0: category / document-type masters, seeded from the built-in lists and what templates already use;
    templates are re-pointed at the canonical spelling so no near-duplicates remain."""
    for kind, base, col in (("category", CATEGORIES, "category"), ("doc_type", DOC_TYPES, "doc_type")):
        canon = {}
        used = [r[0] for r in conn.execute(f"SELECT DISTINCT {col} FROM templates WHERE {col} IS NOT NULL AND trim({col})<>''")]
        for i, name in enumerate(list(base) + sorted(used)):
            name = re.sub(r"\s+", " ", name).strip()
            n = master_norm(name)
            if not n or n in canon:
                continue
            canon[n] = name
            conn.execute("INSERT OR IGNORE INTO master_values (kind, name, norm, sort) VALUES (?,?,?,?)",
                         (kind, name, n, i))
        for (old,) in conn.execute(f"SELECT DISTINCT {col} FROM templates WHERE {col} IS NOT NULL").fetchall():
            new = canon.get(master_norm(old))
            if new and new != old:
                conn.execute(f"UPDATE templates SET {col}=? WHERE {col}=?", (new, old))


def _unique_index(name, table, expr, where):
    """Create a unique index only if the existing data allows it (never fails an upgrade)."""
    def step(conn):
        dup = conn.execute(f"SELECT {expr} k, COUNT(*) c FROM {table} WHERE {where} GROUP BY k HAVING c>1").fetchone()
        if dup:
            conn.execute("INSERT INTO audit_log (user, action, detail) VALUES ('system','upgrade.warning',?)",
                         (f"{table}: duplicate {expr} '{dup[0]}' - unique check not enforced until cleaned up",))
            return
        conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON {table}({expr}) WHERE {where}")
    return step


ENTITY_MCA_COLS = ["roc_registration_no", "company_category", "company_subcategory", "company_class", "listed",
                   "company_status", "small_company", "rd", "last_agm_date", "balance_sheet_date", "books_address",
                   "mca_updated_at"]

# Schema upgrades, applied once each, in order (see Database._migrate). Append only - never edit old entries.
MIGRATIONS = [
    # 1 (v1.1.0): record which environment and app version produced each document
    _add_col("generated", "app_version", "TEXT"),
    # 2 (v2.0): category / document-type masters (no duplicates)
    _steps("""CREATE TABLE IF NOT EXISTS master_values (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, name TEXT NOT NULL, norm TEXT NOT NULL,
                sort INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(kind, norm));""",
           _seed_masters),
    # 3 (v2.0): company details from MCA master data
    _steps(*[_add_col("entities", c, "TEXT") for c in ENTITY_MCA_COLS]),
    # 4 (v2.0): one client per CIN / LLPIN, one person per DIN
    _steps(_unique_index("ux_entities_cin", "entities", "upper(trim(cin))", "cin IS NOT NULL AND trim(cin)<>''"),
           _unique_index("ux_entities_llpin", "entities", "upper(trim(llpin))", "llpin IS NOT NULL AND trim(llpin)<>''"),
           _unique_index("ux_persons_din", "persons", "trim(din)", "din IS NOT NULL AND trim(din)<>''")),
    # 5 (v2.0): client-wise supporting records
    """CREATE TABLE IF NOT EXISTS client_files (
         id INTEGER PRIMARY KEY AUTOINCREMENT,
         entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
         kind TEXT, title TEXT, filename TEXT, file_path TEXT NOT NULL, mime TEXT, size INTEGER, sha256 TEXT,
         text_content TEXT, facts_json TEXT, extract_status TEXT, extract_note TEXT,
         uploaded_by TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(entity_id, sha256));
       CREATE INDEX IF NOT EXISTS ix_client_files_entity ON client_files(entity_id);""",
    # 6 (v2.0): drafts library with revisions
    """CREATE TABLE IF NOT EXISTS drafts (
         id INTEGER PRIMARY KEY AUTOINCREMENT,
         entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
         template_id INTEGER REFERENCES templates(id) ON DELETE SET NULL, template_version INTEGER,
         title TEXT NOT NULL, instruction TEXT, mode TEXT DEFAULT 'template', status TEXT DEFAULT 'Draft',
         meeting_id INTEGER, signatory_link_id INTEGER, layout TEXT DEFAULT 'letterhead',
         values_json TEXT, body_json TEXT, missing_json TEXT, checks_json TEXT, checks_at TEXT,
         current_rev INTEGER DEFAULT 0, final_docx TEXT, final_pdf TEXT, generated_id INTEGER,
         created_by TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT,
         approved_by TEXT, approved_at TEXT, notes TEXT);
       CREATE INDEX IF NOT EXISTS ix_drafts_entity ON drafts(entity_id);
       CREATE INDEX IF NOT EXISTS ix_drafts_status ON drafts(status);
       CREATE TABLE IF NOT EXISTS draft_revisions (
         id INTEGER PRIMARY KEY AUTOINCREMENT,
         draft_id INTEGER NOT NULL REFERENCES drafts(id) ON DELETE CASCADE, rev INTEGER NOT NULL,
         docx_path TEXT, source TEXT, note TEXT, values_json TEXT, user TEXT,
         created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(draft_id, rev));""",
    # 7 (v2.0): MCA master-data uploads awaiting approval
    """CREATE TABLE IF NOT EXISTS master_imports (
         id INTEGER PRIMARY KEY AUTOINCREMENT,
         entity_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
         source_name TEXT, file_path TEXT, parsed_json TEXT, changes_json TEXT, status TEXT DEFAULT 'Pending',
         created_by TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, decided_by TEXT, decided_at TEXT, note TEXT);
       CREATE INDEX IF NOT EXISTS ix_master_imports_entity ON master_imports(entity_id);""",
    # 8 (v2.0): AI usage log (tokens per request) for the usage report
    """CREATE TABLE IF NOT EXISTS ai_usage (
         id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP, user TEXT, purpose TEXT,
         model TEXT, input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0, ok INTEGER DEFAULT 1,
         error TEXT);""",
]
SCHEMA_VERSION = len(MIGRATIONS)
DATA_FOLDERS = ("templates", "letterheads", "branding", "client_files", "drafts", "mca_imports")

ENTITY_FIELDS = [
    ("name", "Name"), ("short_name", "Short name"), ("type", "Entity type"),
    ("cin", "CIN"), ("llpin", "LLPIN"), ("pan", "PAN"), ("tan", "TAN"), ("gstin", "GSTIN"),
    ("registered_office", "Registered office"), ("corporate_office", "Corporate office"),
    ("email", "Email"), ("phone", "Phone"), ("website", "Website"),
    ("incorporation_date", "Date of incorporation"), ("authorised_capital", "Authorised capital (₹)"),
    ("paid_up_capital", "Paid-up capital (₹)"), ("roc", "ROC"), ("ifsca_reg_no", "IFSCA registration no."),
    ("notes", "Notes"),
]
PERSON_FIELDS = [
    ("name", "Name"), ("father_name", "Father's name"), ("din", "DIN / DPIN"), ("pan", "PAN"),
    ("dob", "Date of birth"), ("gender", "Gender"), ("nationality", "Nationality"),
    ("occupation", "Occupation"), ("address", "Address"), ("email", "Email"), ("mobile", "Mobile"),
]
MEETING_FIELDS = [
    ("type", "Meeting type"), ("number", "Meeting no."), ("date", "Date"), ("time", "Time"),
    ("venue", "Venue"), ("mode", "Mode"), ("chairperson", "Chairperson"),
]
ENTITY_TYPES = ["Private Limited", "Public Limited", "One Person Company", "Section 8 Company",
                "LLP", "IFSC Unit (Company)", "IFSC Unit (LLP)", "IFSC Branch", "Partnership Firm", "Other"]
ROLES = ["Director", "Managing Director", "Whole-time Director", "Independent Director",
         "Nominee Director", "Additional Director", "Company Secretary", "CFO", "CEO",
         "Designated Partner", "Partner", "Principal Officer", "Compliance Officer",
         "Authorised Signatory", "Shareholder", "Auditor"]
DIRECTOR_ROLES = ("Director", "Managing Director", "Whole-time Director", "Independent Director",
                  "Nominee Director", "Additional Director")
MEETING_TYPES = ["Board Meeting", "Annual General Meeting", "Extraordinary General Meeting",
                 "Audit Committee", "Nomination and Remuneration Committee", "CSR Committee",
                 "Partners' Meeting", "Other"]
CATEGORIES = ["Incorporation", "Board Meetings", "General Meetings", "Committee Meetings",
              "ROC Filings", "Statutory Registers", "LLP", "IFSCA", "SEZ", "FEMA / RBI",
              "GST / Tax Letters", "IPR", "General Correspondence"]
DOC_TYPES = ["Resolution", "Notice", "Agenda", "Minutes", "Declaration", "Consent", "Application",
             "Covering Letter", "Undertaking", "Affidavit", "Certificate", "Letter", "Other"]


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_USER = contextvars.ContextVar("docgen_user", default=None)


def set_user(name: str | None):
    """Web app: record which signed-in user is acting, for the audit log."""
    _USER.set(name)


def current_user() -> str:
    u = _USER.get()
    if u:
        return u
    try:
        return getpass.getuser()
    except Exception:
        return "user"


class Database:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or paths.db_path())
        # one connection shared by worker threads; every statement goes through a lock
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.isolation_level = None          # autocommit; transactions are explicit (see tx())
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA busy_timeout = 30000")
        for stmt in _split_sql(SCHEMA):
            self.conn.execute(stmt)
        self._migrate()

    # ------------------------------------------------------------ schema upgrades
    def _migrate(self):
        """Bring an existing database up to date WITHOUT touching its data.

        To change the schema in a new version: append ONE entry to MIGRATIONS (near the top of this file). Never edit
        or reorder existing entries. Each runs once, in order, inside its own transaction (all or nothing), and the
        number applied is stored in the database (PRAGMA user_version), so a redeploy only applies the new ones.
        A copy of the database file is kept before any upgrade (backups/pre-upgrade_*.sqlite3).
        """
        with self.lock:
            done = self.conn.execute("PRAGMA user_version").fetchone()[0]
            if done > len(MIGRATIONS):
                raise RuntimeError(f"This database was created by a newer version of RRBP DocGen (schema {done}, "
                                   f"this app knows {len(MIGRATIONS)}). Please update the app.")
            if done < len(MIGRATIONS) and done > 0:
                self._pre_upgrade_copy(done)
            for i, step in enumerate(MIGRATIONS[done:], start=done + 1):
                self.conn.execute("BEGIN")
                try:
                    if callable(step):
                        step(self.conn)
                    else:
                        for stmt in _split_sql(step):
                            self.conn.execute(stmt)
                    self.conn.execute(f"PRAGMA user_version = {i}")
                    self.conn.execute("COMMIT")
                except Exception:
                    self.conn.execute("ROLLBACK")
                    raise

    def _pre_upgrade_copy(self, version):
        try:
            d = paths.data_dir() / "backups"
            d.mkdir(parents=True, exist_ok=True)
            out = d / f"pre-upgrade_v{version}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sqlite3"
            with sqlite3.connect(out) as dst:
                self.conn.backup(dst)
        except Exception as e:  # pragma: no cover - never block start-up for the safety copy
            print("Could not keep a pre-upgrade copy:", e)

    def add_column_if_missing(self, table, column, decl):
        cols = {r["name"] for r in self.q(f"PRAGMA table_info({table})")}
        if column not in cols:
            self.exec(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    # ------------------------------------------------------------ generic
    @contextlib.contextmanager
    def tx(self):
        """All-or-nothing block: every statement inside is committed together or not at all."""
        with self.lock:
            if self.conn.in_transaction:
                yield
                return
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        with self.lock:
            r = self.conn.execute(sql, args).fetchone()
            return dict(r) if r else None

    def exec(self, sql, args=()):
        with self.lock:
            cur = self.conn.execute(sql, args)
            return cur.lastrowid

    def _upsert(self, table, data: dict, fields: list[str]):
        data = {k: data.get(k) for k in fields if k in data}
        if data.get("id"):
            rid = data.pop("id")
            sets = ", ".join(f"{k}=?" for k in data)
            self.exec(f"UPDATE {table} SET {sets} WHERE id=?", (*data.values(), rid))
            return rid
        data.pop("id", None)
        cols = ", ".join(data)
        qs = ", ".join("?" for _ in data)
        return self.exec(f"INSERT INTO {table} ({cols}) VALUES ({qs})", tuple(data.values()))

    def audit(self, action: str, detail: str = ""):
        self.exec("INSERT INTO audit_log (ts, user, action, detail) VALUES (?,?,?,?)",
                  (now(), current_user(), action, detail))

    # ------------------------------------------------------------ settings
    def get_setting(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r and r["value"] is not None else default

    def num_setting(self, key, default: float) -> float:
        """A number from Settings; blank or invalid -> the default (never breaks document building)."""
        try:
            v = self.get_setting(key, "")
            return float(v) if str(v).strip() else float(default)
        except (TypeError, ValueError):
            return float(default)

    def set_setting(self, key, value):
        self.exec("INSERT INTO settings (key, value) VALUES (?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # ------------------------------------------------------------ entities
    def entities(self, search=""):
        s = f"%{search}%"
        return self.q("SELECT * FROM entities WHERE name LIKE ? OR cin LIKE ? OR llpin LIKE ? "
                      "ORDER BY name", (s, s, s))

    def entity(self, eid):
        return self.one("SELECT * FROM entities WHERE id=?", (eid,))

    def save_entity(self, data):
        data = dict(data)
        for k in ("cin", "llpin", "pan", "tan", "gstin"):
            if data.get(k):
                data[k] = str(data[k]).strip().upper()
        try:
            rid = self._upsert("entities", data, ["id"] + [f for f, _ in ENTITY_FIELDS] + ["letterhead_id"]
                               + ENTITY_MCA_COLS)
        except sqlite3.IntegrityError:
            other = self.entity_by_id_no(data.get("cin"), data.get("llpin"))
            raise ValueError(f"Another client already has this CIN / LLPIN: {other['name'] if other else ''}")
        self.audit("entity.save", f"{rid}: {data.get('name')}")
        return rid

    def entity_by_id_no(self, cin=None, llpin=None):
        if cin:
            r = self.one("SELECT * FROM entities WHERE upper(trim(cin))=upper(trim(?))", (cin,))
            if r:
                return r
        if llpin:
            return self.one("SELECT * FROM entities WHERE upper(trim(llpin))=upper(trim(?))", (llpin,))
        return None

    def delete_entity(self, eid):
        self.exec("DELETE FROM entities WHERE id=?", (eid,))
        self.audit("entity.delete", str(eid))

    # ------------------------------------------------------------ persons
    def persons(self, search=""):
        s = f"%{search}%"
        return self.q("SELECT * FROM persons WHERE name LIKE ? OR din LIKE ? ORDER BY name", (s, s))

    def person(self, pid):
        return self.one("SELECT * FROM persons WHERE id=?", (pid,))

    def person_by_din(self, din):
        return self.one("SELECT * FROM persons WHERE trim(din)=trim(?)", (din,)) if din else None

    def save_person(self, data):
        data = dict(data)
        for k in ("din", "pan"):
            if data.get(k):
                data[k] = str(data[k]).strip().upper()
        try:
            rid = self._upsert("persons", data, ["id"] + [f for f, _ in PERSON_FIELDS])
        except sqlite3.IntegrityError:
            raise ValueError(f"Another person already has DIN {data.get('din')}.")
        self.audit("person.save", f"{rid}: {data.get('name')}")
        return rid

    def entity_people(self, eid, active_only=True):
        sql = ("SELECT ep.id AS link_id, ep.role, ep.designation, ep.appointment_date, ep.cessation_date, "
               "ep.shareholding, p.* FROM entity_persons ep JOIN persons p ON p.id=ep.person_id "
               "WHERE ep.entity_id=?")
        if active_only:
            sql += " AND (ep.cessation_date IS NULL OR ep.cessation_date='')"
        return self.q(sql + " ORDER BY ep.id", (eid,))

    def link_person(self, eid, pid, role, designation="", appointment_date="", link_id=None,
                    cessation_date="", shareholding=""):
        data = dict(id=link_id, entity_id=eid, person_id=pid, role=role, designation=designation,
                    appointment_date=appointment_date, cessation_date=cessation_date,
                    shareholding=shareholding)
        return self._upsert("entity_persons", data, list(data))

    def unlink_person(self, link_id):
        self.exec("DELETE FROM entity_persons WHERE id=?", (link_id,))

    # ------------------------------------------------------------ meetings
    def meetings(self, eid):
        return self.q("SELECT * FROM meetings WHERE entity_id=? ORDER BY date DESC, id DESC", (eid,))

    def save_meeting(self, data):
        return self._upsert("meetings", data, ["id", "entity_id"] + [f for f, _ in MEETING_FIELDS])

    def delete_meeting(self, mid):
        self.exec("DELETE FROM meetings WHERE id=?", (mid,))

    def upcoming_meetings(self, limit=10):
        return self.q("SELECT m.*, e.name AS entity_name FROM meetings m JOIN entities e ON e.id=m.entity_id "
                      "WHERE m.date >= date('now','localtime') ORDER BY m.date LIMIT ?", (limit,))

    # ------------------------------------------------------------ templates
    def templates(self, search="", category="", status=""):
        sql = ("SELECT t.*, v.file_path, v.body_text FROM templates t LEFT JOIN template_versions v "
               "ON v.template_id=t.id AND v.version_no=t.current_version WHERE 1=1")
        args = []
        if search:
            for word in search.split():
                sql += " AND (t.title LIKE ? OR t.tags LIKE ? OR t.law_ref LIKE ? OR v.body_text LIKE ?)"
                args += [f"%{word}%"] * 4
        if category:
            sql += " AND t.category=?"
            args.append(category)
        if status:
            sql += " AND t.status=?"
            args.append(status)
        return self.q(sql + " ORDER BY t.category, t.title", args)

    def template(self, tid):
        return self.one("SELECT t.*, v.file_path, v.body_text FROM templates t LEFT JOIN template_versions v "
                        "ON v.template_id=t.id AND v.version_no=t.current_version WHERE t.id=?", (tid,))

    def template_versions(self, tid):
        return self.q("SELECT * FROM template_versions WHERE template_id=? ORDER BY version_no DESC", (tid,))

    def categories(self):
        return [r["name"] for r in self.master_list("category")]

    def doc_types(self):
        return [r["name"] for r in self.master_list("doc_type")]

    def add_template(self, meta: dict, source_docx: Path, notes="Initial version", body_text=""):
        tid = self._upsert("templates", dict(meta, updated_at=now()),
                           ["title", "category", "doc_type", "tags", "status", "law_ref",
                            "applies_to", "filename_pattern", "updated_at"])
        self.add_version(tid, source_docx, notes, body_text, first=True)
        self.audit("template.create", f"{tid}: {meta.get('title')}")
        return tid

    def add_version(self, tid, source_docx: Path, notes="", body_text="", first=False):
        last = self.one("SELECT MAX(version_no) AS v FROM template_versions WHERE template_id=?", (tid,))
        vno = 1 if first or not last or not last["v"] else last["v"] + 1
        dest = paths.sub("templates") / f"T{tid:04d}_v{vno}.docx"
        if Path(source_docx).resolve() != dest.resolve():
            shutil.copy2(source_docx, dest)
        self.exec("INSERT INTO template_versions (template_id, version_no, file_path, notes, body_text) "
                  "VALUES (?,?,?,?,?)", (tid, vno, str(dest), notes, body_text))
        self.exec("UPDATE templates SET current_version=?, updated_at=? WHERE id=?", (vno, now(), tid))
        if not first:
            self.audit("template.version", f"{tid} v{vno}: {notes}")
        return vno

    def update_template_meta(self, tid, meta: dict):
        meta = dict(meta, id=tid, updated_at=now())
        self._upsert("templates", meta, ["id", "title", "category", "doc_type", "tags", "status",
                                         "law_ref", "applies_to", "filename_pattern", "law_review",
                                         "updated_at"])

    def set_template_status(self, tid, status):
        self.exec("UPDATE templates SET status=?, updated_at=? WHERE id=?", (status, now(), tid))
        if status == "Approved":
            t = self.template(tid)
            self.exec("UPDATE template_versions SET approved_by=?, approved_on=? "
                      "WHERE template_id=? AND version_no=?",
                      (current_user(), now(), tid, t["current_version"]))
        self.audit("template.status", f"{tid} -> {status}")

    def flag_law_review(self, law_text: str) -> int:
        rows = self.q("SELECT id FROM templates WHERE law_ref LIKE ?", (f"%{law_text}%",))
        for r in rows:
            self.exec("UPDATE templates SET law_review=1 WHERE id=?", (r["id"],))
        self.audit("template.law_review", f"{law_text}: {len(rows)} flagged")
        return len(rows)

    def delete_template(self, tid):
        self.exec("DELETE FROM templates WHERE id=?", (tid,))
        self.audit("template.delete", str(tid))

    # ------------------------------------------------------------ letterheads
    def letterheads(self):
        return self.q("SELECT l.*, e.name AS entity_name FROM letterheads l "
                      "LEFT JOIN entities e ON e.id=l.entity_id ORDER BY l.entity_id IS NOT NULL, l.name")

    def letterhead(self, lid):
        return self.one("SELECT * FROM letterheads WHERE id=?", (lid,))

    def add_letterhead(self, name, source: Path, entity_id=None, is_default=0):
        lid = self.exec("INSERT INTO letterheads (name, entity_id, file_path, is_default) VALUES (?,?,?,?)",
                        (name, entity_id, "", is_default))
        dest = paths.sub("letterheads") / f"L{lid:04d}.docx"
        shutil.copy2(source, dest)
        self.exec("UPDATE letterheads SET file_path=? WHERE id=?", (str(dest), lid))
        return lid

    def firm_letterhead(self):
        return self.one("SELECT * FROM letterheads WHERE entity_id IS NULL ORDER BY is_default DESC, id LIMIT 1")

    def delete_letterhead(self, lid):
        self.exec("DELETE FROM letterheads WHERE id=?", (lid,))

    # ------------------------------------------------------------ packs
    def packs(self):
        return self.q("SELECT * FROM packs ORDER BY name")

    def save_pack(self, name, template_ids, pid=None):
        return self._upsert("packs", dict(id=pid, name=name, template_ids=json.dumps(template_ids)),
                            ["id", "name", "template_ids"])

    # ------------------------------------------------------------ history
    def log_generation(self, **kw):
        kw.setdefault("user", current_user())
        from . import APP_VERSION
        kw.setdefault("app_version", APP_VERSION)
        kw.setdefault("created_at", now())
        rid = self._upsert("generated", kw, ["template_id", "version_no", "entity_id", "title", "values_json",
                                             "layout", "docx_path", "pdf_path", "sha256", "user", "app_version",
                                             "created_at"])
        self.audit("document.generate", f"{rid}: {kw.get('title')}")
        return rid

    def history(self, search="", limit=500):
        s = f"%{search}%"
        return self.q("SELECT g.*, e.name AS entity_name FROM generated g LEFT JOIN entities e "
                      "ON e.id=g.entity_id WHERE g.title LIKE ? OR e.name LIKE ? "
                      "ORDER BY g.id DESC LIMIT ?", (s, s, limit))

    def audit_entries(self, limit=500):
        return self.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))

    def stats(self):
        return {
            "entities": self.one("SELECT COUNT(*) c FROM entities")["c"],
            "templates": self.one("SELECT COUNT(*) c FROM templates WHERE status='Approved'")["c"],
            "drafts": self.one("SELECT COUNT(*) c FROM templates WHERE status='Draft'")["c"],
            "generated": self.one("SELECT COUNT(*) c FROM generated")["c"],
            "month": self.one("SELECT COUNT(*) c FROM generated WHERE created_at >= date('now','localtime','start of month')")["c"],
        }


    # ------------------------------------------------------------ masters (category / document type)
    MASTER_KINDS = {"category": ("category", "Category"), "doc_type": ("doc_type", "Document type")}

    def master_list(self, kind):
        rows = self.q("SELECT * FROM master_values WHERE kind=? ORDER BY sort, name", (kind,))
        col = self.MASTER_KINDS[kind][0]
        counts = {r["v"]: r["c"] for r in self.q(f"SELECT {col} v, COUNT(*) c FROM templates GROUP BY {col}")}
        for r in rows:
            r["used"] = counts.get(r["name"], 0)
        return rows

    def master_find(self, kind, name):
        return self.one("SELECT * FROM master_values WHERE kind=? AND norm=?", (kind, master_norm(name)))

    def master_canonical(self, kind, name, allow_blank=True):
        """The master spelling for `name`; ValueError if it is not in the master."""
        if not (name or "").strip():
            if allow_blank:
                return ""
            raise ValueError(f"{self.MASTER_KINDS[kind][1]} is required.")
        r = self.master_find(kind, name)
        if not r:
            raise ValueError(f"'{name}' is not in the {self.MASTER_KINDS[kind][1].lower()} master. "
                             "A partner can add it in Settings > Masters.")
        return r["name"]

    def master_add(self, kind, name):
        if kind not in self.MASTER_KINDS:
            raise ValueError("Unknown master")
        name = re.sub(r"\s+", " ", str(name or "")).strip()
        if not name:
            raise ValueError("Enter a name.")
        dup = self.master_find(kind, name)
        if dup:
            raise ValueError(f"'{dup['name']}' already exists - duplicates are not allowed.")
        mx = self.one("SELECT COALESCE(MAX(sort),0)+1 s FROM master_values WHERE kind=?", (kind,))["s"]
        rid = self.exec("INSERT INTO master_values (kind, name, norm, sort) VALUES (?,?,?,?)",
                        (kind, name, master_norm(name), mx))
        self.audit("master.add", f"{kind}: {name}")
        return rid

    def master_rename(self, mid, name):
        r = self.one("SELECT * FROM master_values WHERE id=?", (mid,))
        if not r:
            raise ValueError("Not found")
        name = re.sub(r"\s+", " ", str(name or "")).strip()
        if not name:
            raise ValueError("Enter a name.")
        dup = self.master_find(r["kind"], name)
        if dup and dup["id"] != mid:
            raise ValueError(f"'{dup['name']}' already exists - use Merge instead.")
        col = self.MASTER_KINDS[r["kind"]][0]
        with self.tx():
            self.exec("UPDATE master_values SET name=?, norm=? WHERE id=?", (name, master_norm(name), mid))
            self.exec(f"UPDATE templates SET {col}=? WHERE {col}=?", (name, r["name"]))
        self.audit("master.rename", f"{r['kind']}: {r['name']} -> {name}")

    def master_merge(self, mid, into_id):
        a = self.one("SELECT * FROM master_values WHERE id=?", (mid,))
        b = self.one("SELECT * FROM master_values WHERE id=?", (into_id,))
        if not a or not b or a["kind"] != b["kind"] or a["id"] == b["id"]:
            raise ValueError("Choose two different entries of the same master.")
        col = self.MASTER_KINDS[a["kind"]][0]
        with self.tx():
            self.exec(f"UPDATE templates SET {col}=? WHERE {col}=?", (b["name"], a["name"]))
            self.exec("DELETE FROM master_values WHERE id=?", (mid,))
        self.audit("master.merge", f"{a['kind']}: {a['name']} -> {b['name']}")

    def master_delete(self, mid):
        r = self.one("SELECT * FROM master_values WHERE id=?", (mid,))
        if not r:
            return
        col = self.MASTER_KINDS[r["kind"]][0]
        n = self.one(f"SELECT COUNT(*) c FROM templates WHERE {col}=?", (r["name"],))["c"]
        if n:
            raise ValueError(f"'{r['name']}' is used by {n} template(s). Merge it into another entry instead.")
        self.exec("DELETE FROM master_values WHERE id=?", (mid,))
        self.audit("master.delete", f"{r['kind']}: {r['name']}")

    # ------------------------------------------------------------ stored files (relative to the data folder)
    @staticmethod
    def data_file(rel: str | None) -> Path | None:
        if not rel:
            return None
        p = Path(rel)
        return p if p.is_absolute() else paths.data_dir() / p

    @staticmethod
    def _store(src: Path, sub: str, name: str) -> str:
        dest = paths.data_dir() / sub / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if Path(src).resolve() != dest.resolve():
            shutil.copy2(src, dest)
        return f"{sub}/{name}"

    # ------------------------------------------------------------ client records (supporting files)
    def add_client_file(self, entity_id, src: Path, filename: str, kind="Supporting document", title=""):
        data = Path(src).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        dup = self.one("SELECT * FROM client_files WHERE entity_id=? AND sha256=?", (entity_id, digest))
        if dup:
            return dup["id"], False
        ext = Path(filename).suffix.lower()[:8]
        safe = re.sub(r"[^A-Za-z0-9 ._()-]+", "_", Path(filename).stem)[:80] or "file"
        rid = self.exec("INSERT INTO client_files (entity_id, kind, title, filename, file_path, size, sha256, "
                        "extract_status, uploaded_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (entity_id, kind, title or Path(filename).stem, filename, "", len(data), digest,
                         "Pending", current_user(), now()))
        rel = self._store(src, f"client_files/E{int(entity_id):04d}", f"F{rid:05d}_{safe}{ext}")
        self.exec("UPDATE client_files SET file_path=? WHERE id=?", (rel, rid))
        self.audit("client_file.add", f"{rid}: entity {entity_id} {filename}")
        return rid, True

    def client_files(self, entity_id):
        return self.q("SELECT id, entity_id, kind, title, filename, size, extract_status, extract_note, facts_json, "
                      "uploaded_by, created_at, length(COALESCE(text_content,'')) AS text_len FROM client_files "
                      "WHERE entity_id=? ORDER BY id DESC", (entity_id,))

    def client_file(self, fid):
        return self.one("SELECT * FROM client_files WHERE id=?", (fid,))

    def update_client_file(self, fid, **kw):
        allowed = {"kind", "title", "text_content", "facts_json", "extract_status", "extract_note", "mime"}
        kw = {k: v for k, v in kw.items() if k in allowed}
        if kw:
            self.exec(f"UPDATE client_files SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), fid))

    def delete_client_file(self, fid):
        r = self.client_file(fid)
        if r:
            self.exec("DELETE FROM client_files WHERE id=?", (fid,))
            f = self.data_file(r["file_path"])
            if f and f.exists():
                f.unlink()
            self.audit("client_file.delete", f"{fid}: {r['filename']}")

    # ------------------------------------------------------------ drafts library
    DRAFT_COLS = ["entity_id", "template_id", "template_version", "title", "instruction", "mode", "status",
                  "meeting_id", "signatory_link_id", "layout", "values_json", "body_json", "missing_json",
                  "checks_json", "checks_at", "final_docx", "final_pdf", "generated_id", "approved_by",
                  "approved_at", "notes"]
    DRAFT_STATUSES = ["Draft", "In review", "Approved", "Final"]

    def create_draft(self, **kw):
        kw = {k: v for k, v in kw.items() if k in self.DRAFT_COLS}
        kw.setdefault("status", "Draft")
        kw["created_by"] = current_user()
        kw["created_at"] = kw["updated_at"] = now()
        rid = self.exec(f"INSERT INTO drafts ({', '.join(kw)}) VALUES ({', '.join('?' for _ in kw)})",
                        tuple(kw.values()))
        self.audit("draft.create", f"{rid}: {kw.get('title')}")
        return rid

    def update_draft(self, did, **kw):
        kw = {k: v for k, v in kw.items() if k in self.DRAFT_COLS}
        kw["updated_at"] = now()
        self.exec(f"UPDATE drafts SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), did))

    def draft(self, did):
        return self.one("SELECT d.*, e.name AS entity_name, t.title AS template_title FROM drafts d "
                        "LEFT JOIN entities e ON e.id=d.entity_id LEFT JOIN templates t ON t.id=d.template_id "
                        "WHERE d.id=?", (did,))

    def drafts(self, search="", status="", entity_id=None, limit=500):
        sql = ("SELECT d.id, d.title, d.status, d.mode, d.entity_id, d.current_rev, d.created_by, d.created_at, "
               "d.updated_at, d.approved_by, d.missing_json, d.checks_json, e.name AS entity_name "
               "FROM drafts d LEFT JOIN entities e ON e.id=d.entity_id WHERE 1=1")
        args = []
        if search:
            sql += " AND (d.title LIKE ? OR e.name LIKE ? OR d.instruction LIKE ?)"
            args += [f"%{search}%"] * 3
        if status:
            sql += " AND d.status=?"
            args.append(status)
        if entity_id:
            sql += " AND d.entity_id=?"
            args.append(entity_id)
        return self.q(sql + " ORDER BY d.updated_at DESC, d.id DESC LIMIT ?", (*args, limit))

    def add_revision(self, did, docx: Path, source: str, note="", values_json=None) -> int:
        with self.tx():
            rev = (self.one("SELECT COALESCE(MAX(rev),0) r FROM draft_revisions WHERE draft_id=?", (did,))["r"]) + 1
            rel = self._store(docx, "drafts", f"D{did:05d}_r{rev}.docx")
            self.exec("INSERT INTO draft_revisions (draft_id, rev, docx_path, source, note, values_json, user, "
                      "created_at) VALUES (?,?,?,?,?,?,?,?)",
                      (did, rev, rel, source, note, values_json, current_user(), now()))
            self.exec("UPDATE drafts SET current_rev=?, updated_at=? WHERE id=?", (rev, now(), did))
        self.audit("draft.revision", f"{did} r{rev} ({source}) {note}")
        return rev

    def revisions(self, did):
        return self.q("SELECT * FROM draft_revisions WHERE draft_id=? ORDER BY rev DESC", (did,))

    def revision(self, did, rev=None):
        if rev is None:
            return self.one("SELECT * FROM draft_revisions WHERE draft_id=? ORDER BY rev DESC LIMIT 1", (did,))
        return self.one("SELECT * FROM draft_revisions WHERE draft_id=? AND rev=?", (did, rev))

    def delete_draft(self, did):
        files = [r["docx_path"] for r in self.revisions(did)]
        self.exec("DELETE FROM drafts WHERE id=?", (did,))
        for rel in files:
            f = self.data_file(rel)
            if f and f.exists():
                f.unlink()
        self.audit("draft.delete", str(did))

    # ------------------------------------------------------------ MCA master-data imports
    def add_master_import(self, **kw):
        cols = ["entity_id", "source_name", "file_path", "parsed_json", "changes_json", "status", "note"]
        kw = {k: v for k, v in kw.items() if k in cols}
        kw["created_by"] = current_user()
        kw["created_at"] = now()
        return self.exec(f"INSERT INTO master_imports ({', '.join(kw)}) VALUES ({', '.join('?' for _ in kw)})",
                         tuple(kw.values()))

    def master_import(self, iid):
        return self.one("SELECT m.*, e.name AS entity_name FROM master_imports m LEFT JOIN entities e "
                        "ON e.id=m.entity_id WHERE m.id=?", (iid,))

    def master_imports(self, entity_id=None, status=""):
        sql = ("SELECT m.id, m.entity_id, m.source_name, m.status, m.created_by, m.created_at, m.decided_by, "
               "m.decided_at, m.changes_json, e.name AS entity_name FROM master_imports m "
               "LEFT JOIN entities e ON e.id=m.entity_id WHERE 1=1")
        args = []
        if entity_id:
            sql += " AND m.entity_id=?"
            args.append(entity_id)
        if status:
            sql += " AND m.status=?"
            args.append(status)
        return self.q(sql + " ORDER BY m.id DESC", args)

    def decide_master_import(self, iid, status, note=""):
        self.exec("UPDATE master_imports SET status=?, decided_by=?, decided_at=?, note=? WHERE id=?",
                  (status, current_user(), now(), note, iid))

    # ------------------------------------------------------------ AI usage
    def log_ai(self, purpose, model, input_tokens=0, output_tokens=0, ok=True, error=""):
        self.exec("INSERT INTO ai_usage (ts, user, purpose, model, input_tokens, output_tokens, ok, error) "
                  "VALUES (?,?,?,?,?,?,?,?)", (now(), current_user(), purpose, model, int(input_tokens or 0),
                                              int(output_tokens or 0), 1 if ok else 0, (error or "")[:500]))

    def ai_usage(self, since=None):
        since = since or datetime.now().strftime("%Y-%m-01")
        rows = self.q("SELECT purpose, model, COUNT(*) calls, SUM(input_tokens) input_tokens, "
                      "SUM(output_tokens) output_tokens, SUM(1-ok) failed FROM ai_usage WHERE ts >= ? "
                      "GROUP BY purpose, model ORDER BY calls DESC", (since,))
        return rows

    # ------------------------------------------------------------ backup
    def backup(self, folder: Path, label: str = "backup") -> Path:
        """One zip with the database (consistent snapshot) and every stored file, plus a manifest."""
        from . import APP_VERSION
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = folder / f"RRBP_DocGen_{label}_{stamp}.zip"
        snap = paths.data_dir() / f"snapshot_{stamp}.sqlite3"
        snap.unlink(missing_ok=True)
        with self.lock, sqlite3.connect(snap) as dst:
            self.conn.backup(dst)
        counts = {t: self.one(f"SELECT COUNT(*) c FROM {t}")["c"] for t in
                  ("entities", "persons", "templates", "drafts", "client_files", "generated")}
        files = 0
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, "docgen.sqlite3")
            for sub in DATA_FOLDERS + ("outputs",):
                d = paths.data_dir() / sub
                if d.exists():
                    for f in d.rglob("*"):
                        if f.is_file():
                            z.write(f, f"{sub}/{f.relative_to(d).as_posix()}")
                            files += 1
            z.writestr("manifest.json", json.dumps({
                "app": "RRBP DocGen", "app_version": APP_VERSION, "schema": SCHEMA_VERSION, "created": now(),
                "created_by": current_user(), "rows": counts, "files": files}, indent=2))
        snap.unlink(missing_ok=True)
        if label == "backup":
            self._prune_backups(folder)
            self.set_setting("last_backup", now())
        self.audit("backup", f"{out.name} ({files} files)")
        return out

    @staticmethod
    def inspect_backup(zip_path: Path) -> dict:
        """Check a backup before restoring it. Raises ValueError with a plain-language reason."""
        try:
            z = zipfile.ZipFile(zip_path)
        except zipfile.BadZipFile:
            raise ValueError("This file is not a valid backup (not a zip file).")
        with z:
            names = z.namelist()
            if "docgen.sqlite3" not in names:
                raise ValueError("This is not an RRBP DocGen backup (docgen.sqlite3 missing).")
            for name in names:
                if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
                    raise ValueError("Backup contains an unsafe path: " + name)
            meta = json.loads(z.read("manifest.json")) if "manifest.json" in names else {}
            tmp = paths.data_dir() / "restore_check.sqlite3"
            tmp.write_bytes(z.read("docgen.sqlite3"))
        try:
            with sqlite3.connect(tmp) as c:
                ok = c.execute("PRAGMA integrity_check").fetchone()[0]
                ver = c.execute("PRAGMA user_version").fetchone()[0]
                n = c.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        except sqlite3.DatabaseError:
            raise ValueError("The database inside this backup is damaged.")
        finally:
            tmp.unlink(missing_ok=True)
        if ok != "ok":
            raise ValueError("The database inside this backup failed its integrity check.")
        if ver > SCHEMA_VERSION:
            raise ValueError("This backup was made by a newer version of RRBP DocGen. Update the app first.")
        return {"schema": ver, "clients": n, "app_version": meta.get("app_version", "1.x"),
                "created": meta.get("created", ""), "files": sum(1 for x in names if "/" in x)}

    def restore(self, zip_path: Path) -> dict:
        """Replace all data with a backup. A safety backup of the current data is made first."""
        info = self.inspect_backup(zip_path)
        safety = self.backup(paths.data_dir() / "backups", "before-restore")
        self.lock.acquire()
        try:
            self.conn.close()
            for extra in ("", "-wal", "-shm"):
                Path(str(self.path) + extra).unlink(missing_ok=True)
            for sub in DATA_FOLDERS:
                d = paths.data_dir() / sub
                if d.exists():
                    shutil.rmtree(d)
            with zipfile.ZipFile(zip_path) as z:
                for name in z.namelist():
                    if name == "manifest.json" or name.endswith("/"):
                        continue
                    target = paths.data_dir() / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(name) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        finally:
            self.lock.release()
        self.__init__(self.path)          # re-open and upgrade an older backup to the current schema
        self.audit("restore", f"{Path(zip_path).name}; safety copy {safety.name}")
        info["safety_backup"] = safety.name
        return info

    @staticmethod
    def _prune_backups(folder: Path, keep_daily=30):
        files = sorted(folder.glob("RRBP_DocGen_backup_*.zip"), reverse=True)
        keep, months = set(files[:keep_daily]), set()
        for f in files:
            m = f.stem.split("_")[3][:6]
            if m not in months and len(months) < 12:
                months.add(m)
                keep.add(f)
        for f in files:
            if f not in keep:
                f.unlink(missing_ok=True)
