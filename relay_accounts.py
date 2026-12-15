"""Persistent accounts, signed-in browsers, and Windows device ownership."""

from dataclasses import dataclass
from hashlib import scrypt, sha256
from hmac import compare_digest
import re
from secrets import token_bytes, token_urlsafe
import sqlite3
from time import time


SESSION_SECONDS = 7 * 86400
MIN_PASSWORD_LENGTH = 8
ACCOUNT_NAME = re.compile(r"[a-z0-9_]{3,32}")
DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{16}")


def username(value):
    name = value.strip().lower() if isinstance(value, str) else ""
    return name if ACCOUNT_NAME.fullmatch(name) else None


def password_bytes(value):
    if not isinstance(value, str) or not MIN_PASSWORD_LENGTH <= len(value) <= 128:
        return None
    try:
        return value.encode("utf-8")
    except UnicodeError:
        return None


def password_hash(secret, salt):
    return scrypt(secret, salt=salt, n=32768, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)


def token_hash(secret):
    return sha256(secret.encode("ascii")).digest()


def valid_device(value):
    return isinstance(value, str) and DEVICE_ID.fullmatch(value) is not None


def verify_password(secret, row):
    salt, expected = (row["salt"], row["password"]) if row else (bytes(16), bytes(32))
    matches = compare_digest(password_hash(secret, salt), expected)
    return matches and row is not None


@dataclass(frozen=True)
class Login:
    owner: int
    name: str
    tag: bytes
    expires: int


class Accounts:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS administrator (
                id INTEGER PRIMARY KEY CHECK(id=1),
                name TEXT NOT NULL, salt BLOB NOT NULL, password BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                name TEXT UNIQUE NOT NULL,
                salt BLOB NOT NULL,
                password BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                tag BLOB PRIMARY KEY NOT NULL,
                owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_expires ON sessions(expires);
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY NOT NULL,
                owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                key_hash BLOB UNIQUE NOT NULL
            );
            CREATE INDEX IF NOT EXISTS devices_owner ON devices(owner);
            CREATE TABLE IF NOT EXISTS preferences (
                name TEXT PRIMARY KEY, value INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO preferences VALUES ('registration', 1);
        """)
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(users)")}
        if "disabled" not in columns:
            self.db.execute("ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0")
        if "created" not in columns:
            self.db.execute("ALTER TABLE users ADD COLUMN created INTEGER")

    def administrator(self):
        return self.db.execute("SELECT name, salt, password FROM administrator WHERE id=1").fetchone()

    def set_admin(self, name, salt, digest):
        self.db.execute("INSERT OR REPLACE INTO administrator VALUES(1, ?, ?, ?)", (name, salt, digest))

    def reset_password(self, owner, salt, digest):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            change = self.db.execute("UPDATE users SET salt=?, password=? WHERE id=?", (salt, digest, owner))
            self.db.execute("DELETE FROM sessions WHERE owner=?", (owner,))
            # Keep the device list, but require fresh authorization at each computer.
            self.db.execute("UPDATE devices SET key_hash=randomblob(32) WHERE owner=?", (owner,))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return bool(change.rowcount)

    def registration_open(self):
        return bool(self.db.execute("SELECT value FROM preferences WHERE name='registration'").fetchone()[0])

    def set_registration(self, enabled):
        self.db.execute("UPDATE preferences SET value=? WHERE name='registration'", (enabled,))

    def enabled(self, owner):
        return self.db.execute("SELECT 1 FROM users WHERE id=? AND disabled=0", (owner,)).fetchone() is not None

    def set_disabled(self, owner, disabled):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = self.db.execute("UPDATE users SET disabled=? WHERE id=?", (disabled, owner))
            if disabled:
                self.db.execute("DELETE FROM sessions WHERE owner=?", (owner,))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return bool(result.rowcount)

    def list_users(self, query, page):
        total = self.db.execute("SELECT count(*) FROM users WHERE instr(name, ?) > 0", (query,)).fetchone()[0]
        rows = self.db.execute("""
            SELECT id, name, created, disabled,
                   (SELECT count(*) FROM devices WHERE owner=users.id) AS devices
            FROM users WHERE instr(name, ?) > 0 ORDER BY id DESC LIMIT 25 OFFSET ?
        """, (query, (page - 1) * 25))
        return {"total": total, "users": [dict(row) for row in rows], "registration": self.registration_open()}

    def close(self):
        self.db.close()

    def create_user(self, name, salt, password):
        result = self.db.execute(
            "INSERT OR IGNORE INTO users(name, salt, password, created) VALUES (?, ?, ?, ?)",
            (name, salt, password, int(time())),
        )
        return result.lastrowid if result.rowcount else None

    def find_user(self, name):
        return self.db.execute("SELECT id, salt, password FROM users WHERE name = ?", (name,)).fetchone()

    def new_session(self, owner):
        value = token_urlsafe(32)
        now = int(time())
        self.db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
        self.db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                        (token_hash(value), owner, now + SESSION_SECONDS))
        return value

    def session(self, tag):
        result = self.db.execute("""
            SELECT owner, name, tag, expires FROM sessions
            JOIN users ON users.id = sessions.owner WHERE tag = ? AND expires > ? AND disabled=0
        """, (tag, time())).fetchone()
        return Login(*result) if result else None

    def logout(self, tag):
        self.db.execute("DELETE FROM sessions WHERE tag = ?", (tag,))

    def devices(self, owner):
        return self.db.execute(
            "SELECT id, name FROM devices WHERE owner = ? ORDER BY name, id", (owner,),
        ).fetchall()

    def rename_device(self, owner, device, name):
        return bool(self.db.execute(
            "UPDATE devices SET name=? WHERE owner=? AND id=?", (name, owner, device),
        ).rowcount)

    def owns(self, owner, device):
        return self.db.execute("SELECT 1 FROM devices WHERE id = ? AND owner = ?",
                               (device, owner)).fetchone() is not None

    def bind(self, owner, name, previous=None):
        secret = token_urlsafe(32)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if previous and self.owns(owner, previous):
                # Reauthentication rotates credentials without overwriting the display name.
                self.db.execute("UPDATE devices SET key_hash = ? WHERE id = ? AND owner = ?",
                                (token_hash(secret), previous, owner))
                device = previous
            elif len(self.devices(owner)) < 10:
                device = token_urlsafe(12)
                self.db.execute("INSERT INTO devices VALUES (?, ?, ?, ?)",
                                (device, owner, name, token_hash(secret)))
            else:
                self.db.execute("ROLLBACK")
                return None
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return device, secret

    def device_for_key(self, key):
        row = self.db.execute("SELECT devices.id FROM devices JOIN users ON users.id=devices.owner "
                              "WHERE key_hash = ? AND users.disabled=0",
                              (token_hash(key),)).fetchone()
        return row["id"] if row else None

    def remove_device(self, owner, device):
        removed = self.db.execute("DELETE FROM devices WHERE id = ? AND owner = ?", (device, owner))
        return bool(removed.rowcount)


if __name__ == "__main__":
    import os
    from getpass import getpass

    account = username(input("管理员账号（3–32 位字母、数字或下划线）: "))
    secret = password_bytes(getpass("新密码（8–128 个字符）: "))
    if not account or not secret or secret != password_bytes(getpass("确认密码: ")):
        raise SystemExit("账号或密码无效，或两次密码不一致。")
    store = Accounts(os.environ.get("PHONEPAD_DB", "phonepad.sqlite3"))
    try:
        salt = token_bytes(16)
        store.set_admin(account, salt, password_hash(secret, salt))
    finally:
        store.close()
    print("管理员账号已保存。请重启中继以撤销旧会话。")
