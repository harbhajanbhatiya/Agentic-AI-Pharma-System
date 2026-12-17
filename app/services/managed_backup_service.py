from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
from time import monotonic, time
from uuid import uuid4

from app.config import BACKUP_DIRECTORY, BACKUP_RETENTION_DAYS, BACKUP_INTERVAL_HOURS, BASE_DIR
from app.database import db


PREFIX = "managed_pharmagent_"


def initialize_managed_backups(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS database_backup_history (
            filename TEXT PRIMARY KEY,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            requested_by TEXT REFERENCES customers(customer_id),
            size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
            removed_at TEXT
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS database_backup_schedule (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            next_run REAL NOT NULL,
            lease_token TEXT,
            lease_until REAL,
            last_result TEXT
        )
    """)


def create_backup(admin_id):
    source = db.DB_PATH.resolve(strict=True)
    folder = (BASE_DIR / BACKUP_DIRECTORY).resolve()
    if folder.is_relative_to((BASE_DIR / "app" / "static").resolve()):
        raise ValueError("Backup directory must be outside publicly served assets.")
    folder.mkdir(parents=True, exist_ok=True)
    name = PREFIX + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex + ".db"
    target = folder / name
    partial = target.with_suffix(".partial")
    deadline = monotonic() + 30

    def enforce_deadline(*_):
        if monotonic() > deadline:
            raise TimeoutError("The backup exceeded its time limit.")

    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as original:
            with closing(sqlite3.connect(partial, timeout=5)) as snapshot:
                original.backup(snapshot, pages=128, progress=enforce_deadline, sleep=0.05)
                if snapshot.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise RuntimeError("The SQLite snapshot failed integrity verification.")
        os.replace(partial, target)
        try:
            with closing(db.get_connection()) as conn, conn:
                conn.execute("""
                    INSERT INTO database_backup_history(filename, requested_by, size_bytes)
                    VALUES (?, ?, ?)
                """, (name, admin_id, target.stat().st_size))
        except Exception:
            target.unlink(missing_ok=True)
            raise
    finally:
        partial.unlink(missing_ok=True)
    prune_backups(folder)
    return {"filename": name, "size_bytes": target.stat().st_size}


def prune_backups(folder):
    threshold = (datetime.now(timezone.utc) - timedelta(days=BACKUP_RETENTION_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    with closing(db.get_connection()) as conn, conn:
        old = conn.execute("""
            SELECT filename FROM database_backup_history WHERE created_at < ? AND removed_at IS NULL
        """, (threshold,)).fetchall()
        for row in old:
            name = row["filename"]
            candidate = folder / name
            if (Path(name).name != name or not name.startswith(PREFIX)
                    or candidate.suffix != ".db" or candidate.is_symlink()):
                continue
            candidate.unlink(missing_ok=True)
            conn.execute("UPDATE database_backup_history SET removed_at = CURRENT_TIMESTAMP WHERE filename = ?", (name,))


def list_backups():
    with closing(db.get_connection()) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT filename, created_at, size_bytes, removed_at FROM database_backup_history
            ORDER BY created_at DESC, filename DESC LIMIT 100
        """)]


def run_scheduled_backup():
    if not BACKUP_INTERVAL_HOURS:
        return None
    now = time()
    token = uuid4().hex
    with closing(db.get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            INSERT INTO database_backup_schedule(singleton, next_run) VALUES (1, ?)
            ON CONFLICT DO NOTHING
        """, (now,))
        claim = conn.execute("""
            UPDATE database_backup_schedule SET lease_token = ?, lease_until = ?
            WHERE singleton = 1 AND next_run <= ? AND (lease_until IS NULL OR lease_until < ?)
        """, (token, now + 360, now, now))
        if not claim.rowcount:
            return None

    result = None
    try:
        result = create_backup(None)
    finally:
        with closing(db.get_connection()) as conn, conn:
            conn.execute("""
                UPDATE database_backup_schedule SET next_run = ?, last_result = ?,
                       lease_token = NULL, lease_until = NULL
                WHERE singleton = 1 AND lease_token = ?
            """, (time() + BACKUP_INTERVAL_HOURS * 3600, "SUCCESS" if result else "FAILED", token))
    return result
