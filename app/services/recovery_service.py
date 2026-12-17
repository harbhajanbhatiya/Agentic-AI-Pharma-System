"""Persistent recovery queue for explicit, replay-safe operations and manual review."""

from contextlib import closing
import json
import random
from time import time
from uuid import uuid4

import httpx

from app.config import OLLAMA_ENDPOINT, OLLAMA_MODEL, RECOVERY_MAX_ATTEMPTS
from app.database.db import get_connection


def initialize_recovery(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS recovery_jobs (
            job_id INTEGER PRIMARY KEY,
            operation TEXT NOT NULL CHECK (operation IN ('OLLAMA_PROBE', 'OPERATOR_REVIEW')),
            operation_key TEXT NOT NULL,
            source TEXT NOT NULL,
            category TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN (
                'PENDING', 'RUNNING', 'RETRY_SCHEDULED', 'RECOVERED', 'MANUAL_REVIEW', 'CANCELLED'
            )),
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL CHECK (max_attempts > 0),
            next_attempt REAL NOT NULL,
            last_attempt REAL,
            lease_token TEXT,
            lease_until REAL,
            created_at REAL NOT NULL,
            resolved_at REAL,
            acknowledged_at REAL,
            result TEXT
        )
    """)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS recovery_open_key ON recovery_jobs(operation_key)
        WHERE operation = 'OPERATOR_REVIEW' OR status NOT IN ('RECOVERED', 'CANCELLED')
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS recovery_events (
            event_id INTEGER PRIMARY KEY,
            job_id INTEGER NOT NULL REFERENCES recovery_jobs(job_id),
            event TEXT NOT NULL,
            created_at REAL NOT NULL
        )
    """)


def _event(conn, job_id, event, now):
    conn.execute("INSERT INTO recovery_events(job_id, event, created_at) VALUES (?, ?, ?)", (job_id, event, now))


def _enqueue(conn, operation, key, source, category, now):
    status = "PENDING" if operation == "OLLAMA_PROBE" else "MANUAL_REVIEW"
    row = conn.execute("""
        INSERT INTO recovery_jobs(operation, operation_key, source, category, status,
                                  max_attempts, next_attempt, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT DO NOTHING RETURNING job_id
    """, (operation, key, source, category, status, RECOVERY_MAX_ATTEMPTS, now, now)).fetchone()
    if row:
        _event(conn, row["job_id"], status, now)


def report_ollama_unavailable():
    with closing(get_connection()) as conn, conn:
        _enqueue(conn, "OLLAMA_PROBE", "ollama", "SupervisorAgent", "EXTERNAL_SERVICE_ERROR", time())


def ollama_circuit_open():
    with closing(get_connection()) as conn:
        return conn.execute("""
            SELECT 1 FROM recovery_jobs WHERE operation_key = 'ollama'
            AND status IN ('PENDING', 'RUNNING', 'RETRY_SCHEDULED', 'MANUAL_REVIEW')
        """).fetchone() is not None


def _claim(now):
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        abandoned = conn.execute("""
            UPDATE recovery_jobs
            SET status = CASE WHEN attempts >= max_attempts THEN 'MANUAL_REVIEW' ELSE 'RETRY_SCHEDULED' END,
                lease_token = NULL, lease_until = NULL, next_attempt = ?, result = 'LEASE_EXPIRED'
            WHERE status = 'RUNNING' AND lease_until <= ?
            RETURNING job_id
        """, (now, now)).fetchall()
        for row in abandoned:
            _event(conn, row["job_id"], "LEASE_EXPIRED", now)
        token = uuid4().hex
        job = conn.execute("""
            UPDATE recovery_jobs
            SET status = 'RUNNING', attempts = attempts + 1, last_attempt = ?, lease_token = ?, lease_until = ?
            WHERE job_id = (
                SELECT job_id FROM recovery_jobs WHERE operation = 'OLLAMA_PROBE'
                AND status IN ('PENDING', 'RETRY_SCHEDULED') AND next_attempt <= ?
                ORDER BY next_attempt, job_id LIMIT 1
            ) RETURNING *
        """, (now, token, now + 60, now)).fetchone()
        if job:
            _event(conn, job["job_id"], "RUNNING", now)
        return job


class OllamaModelUnavailable(Exception):
    pass


def _probe_ollama():
    with httpx.stream("GET", OLLAMA_ENDPOINT + "/api/tags", timeout=3, follow_redirects=False) as response:
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_bytes(chunk_size=8192):
            content.extend(chunk)
            if len(content) > 128 * 1024:
                raise ValueError("Ollama model list is too large.")
        installed = json.loads(content)["models"]
    expected = OLLAMA_MODEL if ":" in OLLAMA_MODEL.rsplit("/", 1)[-1] else OLLAMA_MODEL + ":latest"
    if not any(row.get("name") in {expected, OLLAMA_MODEL} for row in installed):
        raise OllamaModelUnavailable


def process_recovery_job(*, probe=_probe_ollama, now=None):
    job = _claim(time() if now is None else now)
    if not job:
        return None

    try:
        probe()
    except httpx.HTTPStatusError as error:
        status_code = error.response.status_code
        result = "AUTHORIZATION_ERROR" if status_code in {401, 403} else "EXTERNAL_SERVICE_ERROR"
        retry = status_code in {408, 429} or 500 <= status_code < 600
    except OllamaModelUnavailable:
        result, retry = "MODEL_UNAVAILABLE", False
    except (httpx.TransportError, TimeoutError, ConnectionError):
        result, retry = "EXTERNAL_SERVICE_ERROR", True
    except Exception:
        result, retry = "MANUAL_INTERVENTION_REQUIRED", False
    else:
        result, retry = "SERVICE_RESPONDED", False

    finished = time() if now is None else now
    status = "MANUAL_REVIEW"
    next_attempt = finished
    if result == "SERVICE_RESPONDED":
        status = "RECOVERED"
    elif retry and job["attempts"] < job["max_attempts"]:
        status = "RETRY_SCHEDULED"
        next_attempt += min(900, 5 * 2 ** (job["attempts"] - 1)) + random.uniform(0, 2)

    with closing(get_connection()) as conn, conn:
        change = conn.execute("""
            UPDATE recovery_jobs SET status = ?, result = ?, next_attempt = ?, resolved_at = ?,
                                     lease_token = NULL, lease_until = NULL
            WHERE job_id = ? AND status = 'RUNNING' AND lease_token = ?
        """, (status, result, next_attempt, finished if status == "RECOVERED" else None,
              job["job_id"], job["lease_token"]))
        if change.rowcount:
            _event(conn, job["job_id"], status, finished)
            return status
        return None


def review_native_failures():
    # The owners of these queues retain their own retry and integrity rules.
    sources = (
        ("InvoiceAgent", "invoice_jobs", "order_id", "job_status IN ('FAILED', 'REVIEW_REQUIRED')", "MANUAL_INTERVENTION_REQUIRED"),
        ("NotificationAgent", "notifications", "notification_id", "notification_status IN ('FAILED', 'REVIEW_REQUIRED')", "MANUAL_INTERVENTION_REQUIRED"),
        ("FulfillmentWorker", "orders", "order_id", "order_status = 'FULFILLMENT_REVIEW_REQUIRED'", "MANUAL_INTERVENTION_REQUIRED"),
        ("PaymentReconciliation", "payment_reconciliation_holds", "cart_id", "1 = 1", "PAYMENT_RECONCILIATION_REQUIRED"),
        ("RefundWorker", "refunds", "refund_id", "refund_status = 'FAILED'", "PAYMENT_RECONCILIATION_REQUIRED"),
    )
    with closing(get_connection()) as conn, conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
        for source, table, key, predicate, category in sources:
            if table not in tables:
                continue
            rows = conn.execute(f"""
                SELECT item.{key} FROM {table} item WHERE {predicate}
                AND NOT EXISTS (
                    SELECT 1 FROM recovery_jobs WHERE operation_key = ? || item.{key}
                ) ORDER BY item.{key} LIMIT 100
            """, (source + ":",)).fetchall()
            for row in rows:
                _enqueue(conn, "OPERATOR_REVIEW", f"{source}:{row[0]}", source, category, time())

        if "agent_activity" in tables:
            failures = conn.execute("""
                SELECT agent_name, date(created_at) AS event_date
                FROM agent_activity
                WHERE status = 'FAILED' AND created_at >= datetime('now', '-1 day')
                  AND agent_name IN ('InventoryIntelligenceAgent', 'InventoryForecastingAgent',
                      'RestockingAgent', 'AutonomousRestockingAgent', 'ReminderAgent', 'FulfillmentAgent')
                GROUP BY agent_name, date(created_at)
            """).fetchall()
            for failure in failures:
                agent = failure["agent_name"]
                _enqueue(conn, "OPERATOR_REVIEW", f"{agent}:{failure['event_date']}", agent,
                         "MANUAL_INTERVENTION_REQUIRED", time())


def recovery_overview():
    with closing(get_connection()) as conn:
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM recovery_jobs GROUP BY status").fetchall())
        jobs = [dict(row) for row in conn.execute("""
            SELECT job_id, operation_key, source, category, status, attempts, max_attempts,
                   created_at, last_attempt, next_attempt, resolved_at, acknowledged_at, result
            FROM recovery_jobs ORDER BY job_id DESC LIMIT 100
        """)]
        return {"counts": counts, "jobs": jobs}


def job_history(job_id):
    with closing(get_connection()) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT event, created_at FROM recovery_events WHERE job_id = ? ORDER BY event_id
        """, (job_id,))]


def update_job(job_id, action):
    now = time()
    with closing(get_connection()) as conn, conn:
        if action == "acknowledge":
            cursor = conn.execute("""
                UPDATE recovery_jobs SET acknowledged_at = ?
                WHERE job_id = ? AND status = 'MANUAL_REVIEW' AND acknowledged_at IS NULL
            """, (now, job_id))
        elif action == "retry":
            cursor = conn.execute("""
                UPDATE recovery_jobs SET status = 'PENDING', next_attempt = ?
                WHERE job_id = ? AND operation = 'OLLAMA_PROBE' AND attempts < max_attempts
                  AND status IN ('RETRY_SCHEDULED', 'MANUAL_REVIEW')
                  AND COALESCE(result, '') NOT IN ('AUTHORIZATION_ERROR', 'MANUAL_INTERVENTION_REQUIRED', 'MODEL_UNAVAILABLE')
            """, (now, job_id))
        elif action == "cancel":
            cursor = conn.execute("""
                UPDATE recovery_jobs SET status = 'CANCELLED', resolved_at = ?
                WHERE job_id = ? AND status IN ('PENDING', 'RETRY_SCHEDULED', 'MANUAL_REVIEW')
            """, (now, job_id))
        else:
            raise ValueError("Unknown recovery action.")
        if not cursor.rowcount:
            return False
        _event(conn, job_id, action.upper(), now)
        return True
