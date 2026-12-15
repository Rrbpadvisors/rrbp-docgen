"""Upgrade self-test: a database created by version 1.0 is upgraded in place and keeps all its data.
Run:  python tests/test_upgrade.py      (prints OK when all checks pass)"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["RRBP_DOCGEN_HOME"] = tempfile.mkdtemp(prefix="docgen_upgrade_test_")

from docgen import db as D  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def main():
    path = Path(os.environ["RRBP_DOCGEN_HOME"]) / "old.sqlite3"
    # a version-1.0 database: original schema, no migrations applied, with client data in it
    con = sqlite3.connect(path)
    con.executescript(D.SCHEMA)
    con.execute("INSERT INTO entities (name, cin) VALUES ('Old Client Private Limited', 'U12345GJ2020PTC000111')")
    con.execute("INSERT INTO generated (title, entity_id, user) VALUES ('Notice v1.0', 1, 'bharat')")
    con.commit()
    check(con.execute("PRAGMA user_version").fetchone()[0] == 0, "old database starts unmigrated")
    con.close()

    db = D.Database(path)                                   # the new version opens it
    cols = {r["name"] for r in db.q("PRAGMA table_info(generated)")}
    check("app_version" in cols, "new column added")
    check(db.one("PRAGMA user_version")["user_version"] == len(D.MIGRATIONS), "migration recorded")
    check(db.entities()[0]["name"] == "Old Client Private Limited", "client data kept")
    check(db.one("SELECT title FROM generated")["title"] == "Notice v1.0", "history kept")
    db.log_generation(title="Notice v1.1", entity_id=1)
    check(db.one("SELECT app_version FROM generated WHERE title='Notice v1.1'")["app_version"], "new rows record version")
    db.conn.close()

    db2 = D.Database(path)                                  # a second start changes nothing
    check(db2.one("SELECT COUNT(*) c FROM generated")["c"] == 2, "restart is harmless")
    print("OK - upgrade keeps all data")


if __name__ == "__main__":
    main()
