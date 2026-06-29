"""Versioned schema migrations + doctor for the AMR SQLite store (PR-1).

schema.sql is the CANONICAL CURRENT shape — a fresh DB gets everything via
init_db's executescript. This module owns the EXISTING-DB upgrade path:
`PRAGMA user_version` tracks where a DB is; run_migrations() applies the
ordered, idempotent steps needed to bring an older DB up to SCHEMA_VERSION.

Split (mirrors the OpenClaw doctor pattern):
  * additive columns        -> db._ensure_columns (always-on, idempotent ALTER)
  * shape changes/backfills -> here (versioned, ordered, `jl doctor --fix`)

Iron law: runtime reads only the current canonical shape; legacy shapes are
upgraded here BEFORE runtime touches them. Every step is idempotent, so a
fresh DB (which already has the canonical shape) runs them as harmless no-ops
and is simply stamped to SCHEMA_VERSION.
"""
from __future__ import annotations

import time
from collections.abc import Callable

SCHEMA_VERSION = 2  # bump when appending a migration below


def _user_version(conn) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _set_user_version(conn, v: int) -> None:
    # PRAGMA does not accept bound params; v is an int we control.
    conn.execute(f"PRAGMA user_version = {int(v)}")


# --- migration steps: (target_version, name, fn) — ordered ascending --------

def _m1_matter_events(conn) -> None:
    """v1: append-only matter_events (matter becomes event-sourced); backfill."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS matter_events (
            id         INTEGER PRIMARY KEY,
            matter_id  INTEGER NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
            ts         INTEGER NOT NULL,
            kind       TEXT NOT NULL,   -- created|status_changed|diagnosis_set|person_linked|conversation_linked|commitment_added|commitment_resolved
            actor      TEXT NOT NULL DEFAULT '',
            detail     TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_matter_events ON matter_events(matter_id, ts)")
    # Backfill: synthesize a 'created' event (carrying current status) per existing
    # matter so replay() of a pre-existing matter is non-empty. Only when empty.
    if conn.execute("SELECT COUNT(*) FROM matter_events").fetchone()[0] == 0:
        import json
        for row in conn.execute("SELECT id, status, diagnosis, created_at FROM matters").fetchall():
            conn.execute(
                "INSERT INTO matter_events (matter_id, ts, kind, actor, detail) VALUES (?,?,?,?,?)",
                (row["id"], row["created_at"], "created", "migration",
                 json.dumps({"backfilled": True, "status": row["status"],
                             "diagnosis": json.loads(row["diagnosis"] or "{}")}, ensure_ascii=False)),
            )


def _m2_outbox_idempotency(conn) -> None:
    """v2: outbox idempotency_key so a double-confirm cannot double-send."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(outbox)")}
    if "idempotency_key" not in have:
        conn.execute("ALTER TABLE outbox ADD COLUMN idempotency_key TEXT NOT NULL DEFAULT ''")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_outbox_idem "
        "ON outbox(idempotency_key) WHERE idempotency_key <> ''"
    )


MIGRATIONS: list[tuple[int, str, Callable]] = [
    (1, "matter_events", _m1_matter_events),
    (2, "outbox_idempotency", _m2_outbox_idempotency),
]


def run_migrations(conn) -> list[str]:
    """Bring an existing DB up to SCHEMA_VERSION. Idempotent. Returns applied names."""
    applied: list[str] = []
    cur = _user_version(conn)
    for version, name, fn in MIGRATIONS:
        if cur < version:
            fn(conn)
            _set_user_version(conn, version)
            conn.commit()
            applied.append(name)
            cur = version
    return applied


def doctor(conn, *, fix: bool = False) -> dict:
    """Report (and with fix=True, repair) schema state.

    `jl doctor`        -> report pending migrations.
    `jl doctor --fix`  -> run pending migrations + rebuild matter projections
                          from the event log (状态可重算 self-heal).
    """
    cur = _user_version(conn)
    pending = [name for v, name, _ in MIGRATIONS if cur < v]
    report: dict = {"schema_version": cur, "target": SCHEMA_VERSION, "pending": pending}
    if fix:
        from . import matter_events
        report["applied"] = run_migrations(conn)
        report["rebuilt_matters"] = matter_events.rebuild_all_matter_projections(conn)
    return report
