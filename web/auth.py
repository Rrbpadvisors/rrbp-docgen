"""Users, passwords and sessions for the web app.

- Passwords are hashed with scrypt (Python standard library), never stored in clear.
- A session is a random token in an HttpOnly cookie; only its SHA-256 hash is stored.
- Five wrong passwords lock the account for 15 minutes.
- Roles: admin (partner: approve templates, users, settings, backups) and staff.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from docgen import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL COLLATE NOCASE,
    full_name TEXT, email TEXT,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'staff',
    active INTEGER NOT NULL DEFAULT 1,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT, last_login TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
    ip TEXT, user_agent TEXT
);
"""

ROLES = {"admin": "Partner / admin", "staff": "Staff"}
SESSION_HOURS = 12
MAX_ATTEMPTS = 5
LOCK_MINUTES = 15
FMT = "%Y-%m-%d %H:%M:%S"


def init(db):
    with db.lock:
        db.conn.executescript(SCHEMA)
        db.conn.commit()


# ------------------------------------------------------------------ passwords
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(dk.hex(), digest)
    except Exception:
        return False


def password_problem(password: str) -> str | None:
    if len(password) < 10:
        return "Password must be at least 10 characters."
    if password.lower() == password or not any(c.isdigit() for c in password):
        return "Use upper- and lower-case letters and at least one number."
    return None


# ------------------------------------------------------------------ users
def user_count(db) -> int:
    return db.one("SELECT COUNT(*) c FROM users")["c"]


def public(u: dict | None) -> dict | None:
    if not u:
        return None
    return {k: u.get(k) for k in ("id", "username", "full_name", "email", "role", "active", "last_login",
                                   "created_at")}


def users(db):
    return [public(u) for u in db.q("SELECT * FROM users ORDER BY role, username")]


def create_user(db, username, full_name, password, role="staff", email=""):
    if role not in ROLES:
        raise ValueError("Unknown role")
    username = username.strip()
    if not username or " " in username:
        raise ValueError("Username is required and cannot contain spaces.")
    if db.one("SELECT id FROM users WHERE username=?", (username,)):
        raise ValueError("That username is already taken.")
    prob = password_problem(password)
    if prob:
        raise ValueError(prob)
    uid = db.exec("INSERT INTO users (username, full_name, email, password_hash, role) VALUES (?,?,?,?,?)",
                  (username, full_name.strip(), email.strip(), hash_password(password), role))
    db.audit("user.create", f"{username} ({role})")
    return uid


def update_user(db, uid, full_name=None, email=None, role=None, active=None, password=None):
    u = db.one("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        raise ValueError("User not found")
    if role is not None and role not in ROLES:
        raise ValueError("Unknown role")
    demoting = (role and role != "admin") or active is False
    if u["role"] == "admin" and demoting:
        others = db.one("SELECT COUNT(*) c FROM users WHERE role='admin' AND active=1 AND id<>?", (uid,))["c"]
        if others == 0:
            raise ValueError("At least one active partner/admin account must remain.")
    if password:
        prob = password_problem(password)
        if prob:
            raise ValueError(prob)
        db.exec("UPDATE users SET password_hash=?, failed_attempts=0, locked_until=NULL WHERE id=?",
                (hash_password(password), uid))
        db.exec("DELETE FROM sessions WHERE user_id=?", (uid,))
    for col, val in (("full_name", full_name), ("email", email), ("role", role)):
        if val is not None:
            db.exec(f"UPDATE users SET {col}=? WHERE id=?", (val, uid))
    if active is not None:
        db.exec("UPDATE users SET active=? WHERE id=?", (1 if active else 0, uid))
        if not active:
            db.exec("DELETE FROM sessions WHERE user_id=?", (uid,))
    db.audit("user.update", f"{u['username']}" + (" (password reset)" if password else ""))


# ------------------------------------------------------------------ login / sessions
def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(db, username: str, password: str, ip="", agent="") -> tuple[str | None, str]:
    """Returns (token, message). token is None on failure."""
    u = db.one("SELECT * FROM users WHERE username=?", (username.strip(),))
    now = datetime.now()
    if not u or not u["active"]:
        verify_password(password, hash_password("x" * 12))  # same timing either way
        return None, "Wrong username or password."
    if u["locked_until"] and datetime.strptime(u["locked_until"], FMT) > now:
        return None, f"Too many wrong attempts. Try again after {u['locked_until'][11:16]}."
    if not verify_password(password, u["password_hash"]):
        n = u["failed_attempts"] + 1
        lock = (now + timedelta(minutes=LOCK_MINUTES)).strftime(FMT) if n >= MAX_ATTEMPTS else None
        db.exec("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                (0 if lock else n, lock, u["id"]))
        db.audit("login.failed", f"{u['username']} from {ip}")
        return None, "Wrong username or password."
    token = secrets.token_urlsafe(32)
    db.exec("INSERT INTO sessions (token_hash, user_id, created_at, expires_at, ip, user_agent) VALUES (?,?,?,?,?,?)",
            (_hash_token(token), u["id"], now.strftime(FMT),
             (now + timedelta(hours=SESSION_HOURS)).strftime(FMT), ip, agent[:200]))
    db.exec("UPDATE users SET failed_attempts=0, locked_until=NULL, last_login=? WHERE id=?",
            (now.strftime(FMT), u["id"]))
    db.exec("DELETE FROM sessions WHERE expires_at < ?", (now.strftime(FMT),))
    return token, "ok"


def session_user(db, token: str | None) -> dict | None:
    if not token:
        return None
    row = db.one("SELECT u.*, s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id "
                 "WHERE s.token_hash=?", (_hash_token(token),))
    if not row or not row["active"]:
        return None
    if datetime.strptime(row["expires_at"], FMT) < datetime.now():
        db.exec("DELETE FROM sessions WHERE token_hash=?", (_hash_token(token),))
        return None
    return row


def logout(db, token: str | None):
    if token:
        db.exec("DELETE FROM sessions WHERE token_hash=?", (_hash_token(token),))


# ------------------------------------------------------------------ first-run setup code
def setup_code() -> str:
    """One-time code needed to create the first admin. Printed at start-up and saved to the data folder."""
    f = paths.data_dir() / "setup_code.txt"
    if f.exists():
        return f.read_text().strip()
    code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
    f.write_text(code)
    return code


def clear_setup_code():
    (paths.data_dir() / "setup_code.txt").unlink(missing_ok=True)
