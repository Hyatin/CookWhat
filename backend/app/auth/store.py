"""Site identity and server-side sessions, independent of application data."""
import hashlib
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

SESSION_SECONDS = 7 * 24 * 3600
COOKIE = "hyatin_session"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
MIGRATION = """
CREATE TABLE accounts (
    id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL
);
CREATE TABLE sessions (
    digest TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    expires INTEGER NOT NULL
);
CREATE INDEX session_expiry ON sessions(expires);
CREATE TABLE auth_attempts (
    bucket TEXT PRIMARY KEY, expires INTEGER NOT NULL, attempts INTEGER NOT NULL
);
"""


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def connection(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
    finally:
        db.close()


class IdentityStore:
    def __init__(self, path: Path, application_migration: str = "", *, local_auth=True):
        self.path = path
        # Create with restrictive permissions before SQLite opens the file.
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=True)
        path.chmod(0o600)
        # One transactional migration, safe to repeat and safe across concurrent startups.
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in MIGRATION.split(";"):
                    if statement.strip():
                        db.execute(statement)
                db.execute("PRAGMA user_version = 1")
            elif version != 1:
                raise RuntimeError("Unsupported identity schema version")
            for statement in application_migration.split(";"):
                if statement.strip():
                    db.execute(statement)
        if local_auth:
            self.hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1)
            self.hash_slots = BoundedSemaphore(2)
            self.dummy = self.hasher.hash(secrets.token_urlsafe())

    def connect(self):
        return connection(self.path)

    def limit(self, operation, peer, username):
        now = int(time.time())
        limits = [(f"{operation}:peer:{peer}", 20 if operation == "login" else 8)]
        if operation == "login":
            limits.append((f"login:username:{username}", 8))
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM auth_attempts WHERE expires <= ?", (now,))
            for key, limit in limits:
                bucket = digest(key)
                current = db.execute("SELECT attempts FROM auth_attempts WHERE bucket = ?", (bucket,)).fetchone()
                if current and current["attempts"] >= limit:
                    return False
                db.execute("""INSERT INTO auth_attempts VALUES (?, ?, 1)
                           ON CONFLICT(bucket) DO UPDATE SET attempts = attempts + 1""", (bucket, now + 600))
        return True

    def authenticate(self, username, password, register=False):
        if register:
            password_hash = self.hasher.hash(password)
            account = {"id": uuid4().hex, "username": username}
            with self.connect() as db:
                inserted = db.execute("INSERT INTO accounts VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING",
                                      (account["id"], username, password_hash))
                return account if inserted.rowcount else None
        with self.connect() as db:
            row = db.execute("SELECT * FROM accounts WHERE username = ?", (username,)).fetchone()
        stored = row["password_hash"] if row else self.dummy
        try:
            self.hasher.verify(stored, password)
        except VerifyMismatchError:
            return None
        if row is None:
            return None
        if self.hasher.check_needs_rehash(stored):
            with self.connect() as db:
                db.execute("UPDATE accounts SET password_hash = ? WHERE id = ? AND password_hash = ?",
                           (self.hasher.hash(password), row["id"], stored))
        return {"id": row["id"], "username": row["username"]}

    def current(self, token):
        if not token or not TOKEN.fullmatch(token):
            return None
        with self.connect() as db:
            row = db.execute("""SELECT accounts.id, accounts.username FROM sessions JOIN accounts
                             ON accounts.id = sessions.account_id WHERE digest = ? AND expires > ?""",
                             (digest(token), int(time.time()))).fetchone()
        return dict(row) if row else None

    def rotate(self, account_id, previous):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            if previous:
                db.execute("DELETE FROM sessions WHERE digest = ?", (digest(previous),))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest(token), account_id, now + SESSION_SECONDS))
        return token

    def revoke(self, token):
        if token:
            with self.connect() as db:
                db.execute("DELETE FROM sessions WHERE digest = ?", (digest(token),))
