"""SQLite storage: master data, template library, letterheads, generation log, audit."""
from __future__ import annotations

import contextvars
import getpass
import json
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


# Schema upgrades, applied once each, in order (see Database._migrate). Append only.
MIGRATIONS = [
    # 1 (v1.1.0): record which environment and app version produced each document
    _add_col("generated", "app_version", "TEXT"),
]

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
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._migrate()

    # ------------------------------------------------------------ schema upgrades
    def _migrate(self):
        """Bring an existing database up to date WITHOUT touching its data.

        To change the schema in a new version: append ONE entry to MIGRATIONS (near the top of this file). Never edit
        or reorder existing entries. Each runs once, in order, and the number of migrations applied
        is stored in the database (PRAGMA user_version), so a redeploy only applies the new ones.
        """
        with self.lock:
            done = self.conn.execute("PRAGMA user_version").fetchone()[0]
            for i, step in enumerate(MIGRATIONS[done:], start=done + 1):
                if callable(step):
                    step(self.conn)
                else:
                    self.conn.executescript(step)
                self.conn.execute(f"PRAGMA user_version = {i}")
                self.conn.commit()

    def add_column_if_missing(self, table, column, decl):
        cols = {r["name"] for r in self.q(f"PRAGMA table_info({table})")}
        if column not in cols:
            self.exec(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    # ------------------------------------------------------------ generic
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
            self.conn.commit()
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
        self.exec("INSERT INTO audit_log (user, action, detail) VALUES (?,?,?)",
                  (current_user(), action, detail))

    # ------------------------------------------------------------ settings
    def get_setting(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r and r["value"] is not None else default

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
        rid = self._upsert("entities", data, ["id"] + [f for f, _ in ENTITY_FIELDS] + ["letterhead_id"])
        self.audit("entity.save", f"{rid}: {data.get('name')}")
        return rid

    def delete_entity(self, eid):
        self.exec("DELETE FROM entities WHERE id=?", (eid,))
        self.audit("entity.delete", str(eid))

    # ------------------------------------------------------------ persons
    def persons(self, search=""):
        s = f"%{search}%"
        return self.q("SELECT * FROM persons WHERE name LIKE ? OR din LIKE ? ORDER BY name", (s, s))

    def person(self, pid):
        return self.one("SELECT * FROM persons WHERE id=?", (pid,))

    def save_person(self, data):
        rid = self._upsert("persons", data, ["id"] + [f for f, _ in PERSON_FIELDS])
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
                      "WHERE m.date >= date('now') ORDER BY m.date LIMIT ?", (limit,))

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
        used = [r["category"] for r in self.q("SELECT DISTINCT category FROM templates WHERE category<>''")]
        return sorted(set(CATEGORIES) | set(used))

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
        rid = self._upsert("generated", kw, ["template_id", "version_no", "entity_id", "title", "values_json",
                                             "layout", "docx_path", "pdf_path", "sha256", "user", "app_version"])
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
            "month": self.one("SELECT COUNT(*) c FROM generated WHERE created_at >= date('now','start of month')")["c"],
        }

    # ------------------------------------------------------------ backup
    def backup(self, folder: Path) -> Path:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = folder / f"RRBP_DocGen_backup_{stamp}.zip"
        snap = paths.data_dir() / "snapshot.sqlite3"
        snap.unlink(missing_ok=True)
        with self.lock, sqlite3.connect(snap) as dst:
            self.conn.backup(dst)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, "docgen.sqlite3")
            for sub in ("templates", "letterheads", "branding"):
                d = paths.data_dir() / sub
                if d.exists():
                    for f in d.rglob("*"):
                        if f.is_file():
                            z.write(f, f"{sub}/{f.relative_to(d)}")
        snap.unlink(missing_ok=True)
        self._prune_backups(folder)
        self.set_setting("last_backup", now())
        self.audit("backup", str(out))
        return out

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

    def restore(self, zip_path: Path):
        with zipfile.ZipFile(zip_path) as z:
            if "docgen.sqlite3" not in z.namelist():
                raise ValueError("This is not an RRBP DocGen backup (docgen.sqlite3 missing).")
            for name in z.namelist():
                if name.startswith("/") or ".." in Path(name).parts:
                    raise ValueError("Backup contains an unsafe path: " + name)
        self.lock.acquire()
        self.conn.close()
        for extra in ("-wal", "-shm"):
            Path(str(self.path) + extra).unlink(missing_ok=True)
        with zipfile.ZipFile(zip_path) as z:
            for name in z.namelist():
                target = paths.data_dir() / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(name) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        self.lock.release()
        self.__init__(self.path)
        self.audit("restore", str(zip_path))
