"""Structured execution links for monitored agents. Stores no request content."""

from contextlib import closing
from contextvars import ContextVar
from time import time
from itertools import count
from uuid import uuid4

from app.database.db import get_connection

_current = ContextVar("agent_trace", default=None)


def enter_span():
    parent = _current.get()
    execution = str(uuid4())
    sequence = parent[5] if parent else count()
    span = (execution, parent[1] if parent else execution, parent[0] if parent else None,
            time(), next(sequence), sequence)
    return span, _current.set(span)


def exit_span(token):
    _current.reset(token)


def initialize_agent_traces(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agent_trace_spans (
            execution_id TEXT PRIMARY KEY,
            correlation_id TEXT NOT NULL,
            parent_execution_id TEXT,
            started_at REAL NOT NULL,
            position INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS agent_trace_correlation
        ON agent_trace_spans(correlation_id, started_at)
    """)


def add_trace_span(conn, execution_id):
    span = _current.get()
    if span and execution_id == span[0] and conn.execute(
        "SELECT 1 FROM sqlite_schema WHERE name = 'agent_trace_spans'"
    ).fetchone():
        conn.execute("INSERT INTO agent_trace_spans VALUES (?, ?, ?, ?, ?)", span[:5])


def agent_traces(correlation_id=None):
    with closing(get_connection()) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_schema WHERE name = 'agent_activity'").fetchone():
            return []
        params = (correlation_id,) if correlation_id else ()
        where = "WHERE t.correlation_id = ?" if correlation_id else "WHERE t.parent_execution_id IS NULL"
        order = "t.position ASC" if correlation_id else "t.started_at DESC, t.execution_id"
        return [dict(row) for row in conn.execute(f"""
            SELECT t.*, a.agent_name, a.action, a.status, a.decision, a.duration_ms
            FROM agent_trace_spans t JOIN agent_activity a USING(execution_id)
            {where} ORDER BY {order} LIMIT 100
        """, params)]
