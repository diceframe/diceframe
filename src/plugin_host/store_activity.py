"""SQLite authority for a single independently hosted content store."""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

PAIR_SECONDS = 600
MAX_DEVICES = 16
MAX_FAVORITES = 2000
MAX_IDENTITIES = 100_000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS identities (
    id INTEGER PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS devices (
    digest TEXT PRIMARY KEY,
    identity INTEGER NOT NULL REFERENCES identities(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS pairing (
    digest TEXT PRIMARY KEY,
    device TEXT NOT NULL REFERENCES devices(digest) ON DELETE CASCADE,
    expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    identity INTEGER NOT NULL REFERENCES identities(id) ON DELETE CASCADE,
    package TEXT NOT NULL,
    liked INTEGER NOT NULL DEFAULT 0 CHECK (liked IN (0, 1)),
    rating INTEGER CHECK (rating BETWEEN 1 AND 5),
    favorite INTEGER NOT NULL DEFAULT 0 CHECK (favorite IN (0, 1)),
    PRIMARY KEY (identity, package)
);
CREATE INDEX IF NOT EXISTS activity_package ON activity (package);
CREATE INDEX IF NOT EXISTS devices_identity ON devices (identity);
"""


class ActivityError(Exception):
    def __init__(self, status: int, reason: str, **details):
        super().__init__(reason)
        self.status = status
        self.reason = reason
        self.details = details


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _secret(size: int) -> str:
    return secrets.token_urlsafe(size)


class StoreActivity:
    def __init__(self, database: Path, *, max_identities: int = MAX_IDENTITIES):
        self.database = database
        self.max_identities = max_identities
        self.database.parent.mkdir(parents=True, exist_ok=True)
        init_db = sqlite3.connect(self.database, timeout=5.0, isolation_level=None)
        try:
            init_db.execute("PRAGMA busy_timeout = 5000")
            init_db.execute("PRAGMA journal_mode = WAL")
        finally:
            init_db.close()
        with self.transaction() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def transaction(self, *, write=False):
        db = sqlite3.connect(self.database, timeout=5.0)
        try:
            db.execute("PRAGMA busy_timeout = 5000")
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _identity(db, token: str) -> int:
        row = db.execute("SELECT identity FROM devices WHERE digest = ?", (_digest(token),)).fetchone()
        if row is None:
            raise ActivityError(401, "unauthorized")
        return row[0]

    def connect(self, pair_code=None):
        token = _secret(32)
        now = int(time.time())
        with self.transaction(write=True) as db:
            db.execute("DELETE FROM pairing WHERE expires <= ?", (now,))
            if pair_code:
                code_digest = _digest(pair_code)
                row = db.execute(
                    "SELECT identity FROM pairing JOIN devices ON device = devices.digest "
                    "WHERE pairing.digest = ? AND expires > ?", (code_digest, now),
                ).fetchone()
                if row is None:
                    raise ActivityError(401, "unauthorized")
                identity = row[0]
                (count,) = db.execute("SELECT count(*) FROM devices WHERE identity = ?", (identity,)).fetchone()
                if count >= MAX_DEVICES:
                    raise ActivityError(409, "devices_full")
                db.execute("DELETE FROM pairing WHERE digest = ?", (code_digest,))
            else:
                (total,) = db.execute("SELECT count(*) FROM identities").fetchone()
                if total >= self.max_identities:
                    raise ActivityError(429, "rate_limited")
                identity = db.execute("INSERT INTO identities DEFAULT VALUES").lastrowid
            db.execute("INSERT INTO devices VALUES (?, ?)", (_digest(token), identity))
        return {"token": token}

    def pair(self, token):
        code = _secret(18)
        with self.transaction(write=True) as db:
            identity = self._identity(db, token)
            (count,) = db.execute("SELECT count(*) FROM devices WHERE identity = ?", (identity,)).fetchone()
            if count >= MAX_DEVICES:
                raise ActivityError(409, "devices_full")
            db.execute("DELETE FROM pairing WHERE device = ? OR expires <= ?", (_digest(token), int(time.time())))
            db.execute("INSERT INTO pairing VALUES (?, ?, ?)", (
                _digest(code), _digest(token), int(time.time()) + PAIR_SECONDS,
            ))
        return {"pair_code": code, "expires_in": PAIR_SECONDS}

    def disconnect(self, token):
        with self.transaction(write=True) as db:
            cursor = db.execute("DELETE FROM devices WHERE digest = ?", (_digest(token),))
            if cursor.rowcount == 0:
                raise ActivityError(401, "unauthorized")
        return {}

    def delete(self, token):
        with self.transaction(write=True) as db:
            db.execute("DELETE FROM identities WHERE id = ?", (self._identity(db, token),))
        return {}

    @staticmethod
    def _stats(db, packages, features):
        active = set(packages)
        aggregate = {
            package: (likes, count, average)
            for package, likes, count, average in db.execute(
                "SELECT package, sum(liked), count(rating), avg(rating) FROM activity "
                "WHERE liked OR rating IS NOT NULL GROUP BY package",
            )
            if package in active
        }
        result = {}
        for package in packages:
            likes, count, average = aggregate.get(package, (0, 0, None))
            result[package] = {}
            if "likes" in features:
                result[package]["likes"] = likes
            if "ratings" in features:
                result[package].update(rating_count=count, rating_average=average)
        return result

    @staticmethod
    def _personal(db, identity, packages, features):
        rows = db.execute(
            "SELECT package, liked, rating FROM activity WHERE identity = ? AND (liked OR rating IS NOT NULL)",
            (identity,),
        )
        return {
            package: ({"liked": bool(liked)} if "likes" in features else {})
            | ({"rating": rating} if "ratings" in features else {})
            for package, liked, rating in rows if package in packages
        }

    def status(self, token, packages, features):
        with self.transaction() as db:
            identity = self._identity(db, token) if token else None
            return {
                "protocol": 1, "features": list(features), "stats": self._stats(db, packages, features),
                "personal": self._personal(db, identity, packages, features) if identity is not None else {},
            }

    @staticmethod
    def _clean(db, identity, package):
        db.execute(
            "DELETE FROM activity WHERE identity = ? AND package = ? AND NOT liked AND rating IS NULL AND NOT favorite",
            (identity, package),
        )

    def react(self, token, package, reaction, value, features):
        with self.transaction(write=True) as db:
            identity = self._identity(db, token)
            db.execute("INSERT OR IGNORE INTO activity (identity, package) VALUES (?, ?)", (identity, package))
            if reaction == "like":
                db.execute("UPDATE activity SET liked = ? WHERE identity = ? AND package = ?", (value, identity, package))
            else:
                db.execute("UPDATE activity SET rating = ? WHERE identity = ? AND package = ?", (value, identity, package))
            self._clean(db, identity, package)
            packages = {package}
            personal = self._personal(db, identity, packages, features).get(package, {})
            return {"id": package, "stats": self._stats(db, packages, features)[package],
                    "personal": ({"liked": False, "rating": None} | personal)}

    @staticmethod
    def _favorites(db, identity):
        (revision,) = db.execute("SELECT revision FROM identities WHERE id = ?", (identity,)).fetchone()
        ids = [package for (package,) in db.execute(
            "SELECT package FROM activity WHERE identity = ? AND favorite ORDER BY package", (identity,),
        )]
        return {"ids": ids, "revision": revision}

    def favorites(self, token):
        with self.transaction() as db:
            return {"favorites": self._favorites(db, self._identity(db, token))}

    def favorite(self, token, package, favorite, revision, packages):
        with self.transaction(write=True) as db:
            identity = self._identity(db, token)
            snapshot = self._favorites(db, identity)
            if (package in snapshot["ids"]) == favorite:
                return {"favorites": snapshot}
            if revision != snapshot["revision"]:
                raise ActivityError(409, "sync_conflict", favorites=snapshot)
            if favorite and package not in packages:
                raise ActivityError(404, "package_missing")
            if favorite and len(snapshot["ids"]) >= MAX_FAVORITES:
                raise ActivityError(409, "favorites_full")
            db.execute(
                "INSERT INTO activity (identity, package, favorite) VALUES (?, ?, ?) "
                "ON CONFLICT(identity, package) DO UPDATE SET favorite = excluded.favorite",
                (identity, package, favorite),
            )
            self._clean(db, identity, package)
            db.execute("UPDATE identities SET revision = revision + 1 WHERE id = ?", (identity,))
            return {"favorites": self._favorites(db, identity)}
