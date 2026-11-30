"""vrcn_host.db - the two local SQLite files (the `Db` / `LocalDb` protocols): vrcn.sqlite3 (personal, stays on the PC) and neglect.sqlite3 (wiped
with the package).

One connection per file with `check_same_thread=False` and a lock: the methods are synchronous and meant for the worker thread, but a UI-thread call
(a settings page reading a count) is safe too. WAL mode, foreign keys on. `migrate(name, steps)` runs the steps of `name` that have not run yet
(`_migrations` table, like neglect/database.py's per-feature lists); `_meta` is a key / value table for small state (schema notes, etags)."""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path

log = logging.getLogger("vrcn.db")


class SqliteDb:
    def __init__(self, path: Path):
        self.path = Path(path)
        if str(self.path) not in (":memory:",):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=10)
        self._lock = threading.RLock()
        with self._lock:
            try:
                self.conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.DatabaseError:
                pass
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("CREATE TABLE IF NOT EXISTS _migrations (name TEXT PRIMARY KEY, done INTEGER NOT NULL)")
            self.conn.execute("CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, value TEXT)")

    def fetch(self, sql: str, params: tuple | list = ()) -> list[tuple]:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    def fetchone(self, sql: str, params: tuple | list = ()) -> tuple | None:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchone()

    def write(self, sql: str, params: tuple | list = ()) -> int:
        with self._lock:
            cur = self.conn.execute(sql, tuple(params))
            return int(cur.lastrowid or 0) if sql.lstrip().upper().startswith("INSERT") else cur.rowcount

    def executemany(self, sql: str, rows: list[tuple] | list[list]) -> int:
        with self._lock, self.conn:
            cur = self.conn.executemany(sql, [tuple(r) for r in rows])
            return cur.rowcount

    def migrate(self, name: str, steps: list[str]) -> int:
        with self._lock:
            row = self.conn.execute("SELECT done FROM _migrations WHERE name=?", (name,)).fetchone()
            done = int(row[0]) if row else 0
            for step in steps[done:]:
                self.conn.executescript(step)
            self.conn.execute("INSERT OR REPLACE INTO _migrations (name, done) VALUES (?,?)", (name, len(steps)))
            return max(0, len(steps) - done)

    def meta_get(self, key: str, default: str = "") -> str:
        row = self.fetchone("SELECT value FROM _meta WHERE key=?", (key,))
        return str(row[0]) if row and row[0] is not None else default

    def meta_set(self, key: str, value: str) -> None:
        self.write("INSERT OR REPLACE INTO _meta (key, value) VALUES (?,?)", (key, str(value)))

    def close(self) -> None:
        with self._lock:
            try:
                self.conn.close()
            except sqlite3.Error:
                pass


class LocalDb:
    """`personal` + `neglect`. `open_neglect()` creates the Neglect file lazily (stage 2 only), `close()` closes both."""

    def __init__(self, personal_path: Path, neglect_path: Path, open_neglect: bool = True):
        self.personal_path, self.neglect_path = Path(personal_path), Path(neglect_path)
        self.personal = SqliteDb(self.personal_path)
        self._neglect: SqliteDb | None = SqliteDb(self.neglect_path) if open_neglect else None

    @property
    def neglect(self) -> SqliteDb:
        if self._neglect is None:
            self._neglect = SqliteDb(self.neglect_path)
        return self._neglect

    def close_neglect(self) -> None:
        if self._neglect is not None:
            self._neglect.close()
            self._neglect = None

    def close(self) -> None:
        self.personal.close()
        self.close_neglect()


__all__ = ["LocalDb", "SqliteDb"]
