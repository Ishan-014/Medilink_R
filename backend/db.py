"""One place for database access. Every use is committed. A few connections stay open to be used again."""

import os
from collections import deque
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import Json, RealDictCursor

load_dotenv()

__all__ = ["Json", "audit", "connect", "execute", "fetch_all", "fetch_one"]


_idle: deque = deque(maxlen=4)      # a full deque drops its oldest connection, which closes it


def _open() -> Any:
    return psycopg2.connect(
        dbname=os.getenv("MEDILINK_DB_NAME", "medilink"),
        host=os.getenv("MEDILINK_DB_HOST", "localhost"),
        port=os.getenv("MEDILINK_DB_PORT", "5432"),
        user=os.getenv("MEDILINK_DB_USER", "postgres"),
        password=os.getenv("MEDILINK_DB_PASSWORD"),
        connect_timeout=5,
    )


def _take() -> Any:
    """An open connection that still works, or a new one."""
    while True:
        try:
            conn = _idle.pop()
        except IndexError:
            return _open()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT 1")
            conn.rollback()
            return conn
        except psycopg2.Error:      # the database was restarted
            conn.close()


@contextmanager
def connect() -> Iterator[Any]:
    conn = _take()
    try:
        with conn:          # commit, or roll back on an error
            yield conn
    except BaseException:
        conn.close()
        raise
    _idle.append(conn)


def fetch_all(sql: str, params: Any = ()) -> list[dict]:
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]


def fetch_one(sql: str, params: Any = ()) -> dict | None:
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
        return dict(row) if row else None


def execute(sql: str, params: Any = ()) -> int:
    with connect() as conn, conn.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.rowcount


def audit(actor: str, role: str, action: str, patient_id: str | None = None, **detail: Any) -> None:
    execute(
        "INSERT INTO audit_log (actor, role, action, patient_id, detail) VALUES (%s, %s, %s, %s, %s)",
        (actor, role, action, patient_id, Json(detail)),
    )
