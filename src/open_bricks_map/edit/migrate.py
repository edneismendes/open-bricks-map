"""Apply the editing database migrations (``migrations/*.sql``) in order, once each."""

from __future__ import annotations

from importlib import resources
from typing import Any

SCHEMA = "obm_edit"
_LOCK_KEY = 4_242_0001  # pg_advisory_xact_lock key: one migrator at a time

_BOOTSTRAP = f"""
CREATE SCHEMA IF NOT EXISTS {SCHEMA};
CREATE TABLE IF NOT EXISTS {SCHEMA}.schema_migrations (
    version    text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
"""


def migration_files() -> list[tuple[str, str]]:
    """``(version, sql)`` for every migration shipped in the package, sorted by name."""
    folder = resources.files("open_bricks_map.edit.migrations")
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".sql")), key=lambda f: f.name)
    return [(f.name.removesuffix(".sql"), f.read_text(encoding="utf-8")) for f in files]


def applied_versions(conn: Any) -> set[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"{SCHEMA}.schema_migrations",))
        if cur.fetchone()[0] is None:
            return set()
        cur.execute(f"SELECT version FROM {SCHEMA}.schema_migrations")
        return {row[0] for row in cur.fetchall()}


def pending(conn: Any) -> list[tuple[str, str]]:
    done = applied_versions(conn)
    return [(v, sql) for v, sql in migration_files() if v not in done]


def migrate(conn: Any) -> list[str]:
    """Apply pending migrations, each in its own transaction. Returns the versions applied."""
    applied: list[str] = []
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        cur.execute(_BOOTSTRAP)
    for version, sql in pending(conn):
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
            cur.execute(f"SELECT 1 FROM {SCHEMA}.schema_migrations WHERE version = %s", (version,))
            if cur.fetchone():
                continue
            cur.execute(sql)
            cur.execute(f"INSERT INTO {SCHEMA}.schema_migrations (version) VALUES (%s)", (version,))
        applied.append(version)
    return applied
