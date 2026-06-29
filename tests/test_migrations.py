"""PR-1: versioned migrations — fresh DB stamps to SCHEMA_VERSION; a simulated
legacy DB (no matter_events, user_version=0) is brought up idempotently."""
from __future__ import annotations

from jl import db, migrations


def test_fresh_db_is_stamped_current():
    conn = db.connect(":memory:")
    db.init_db(conn)
    assert migrations._user_version(conn) == migrations.SCHEMA_VERSION
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "matter_events" in tables
    cols = {r[1] for r in conn.execute("PRAGMA table_info(outbox)")}
    assert "idempotency_key" in cols


def test_legacy_db_migrates_and_backfills():
    conn = db.connect(":memory:")
    db.init_db(conn)
    # Pre-existing matter, then simulate a pre-event-sourcing DB.
    mid = db.create_matter(conn, title="old", status="handled")
    conn.execute("DELETE FROM matter_events")
    conn.execute("DROP TABLE matter_events")
    migrations._set_user_version(conn, 0)
    conn.commit()

    applied = migrations.run_migrations(conn)
    assert applied == ["matter_events", "outbox_idempotency"]
    assert migrations._user_version(conn) == migrations.SCHEMA_VERSION
    # Backfill synthesized a 'created' event carrying the prior status.
    rows = conn.execute(
        "SELECT kind, detail FROM matter_events WHERE matter_id=?", (mid,)).fetchall()
    assert rows and rows[0]["kind"] == "created"


def test_run_migrations_idempotent():
    conn = db.connect(":memory:")
    db.init_db(conn)
    assert migrations.run_migrations(conn) == []  # already current → no-op


def test_doctor_reports_clean_after_init():
    conn = db.connect(":memory:")
    db.init_db(conn)
    rep = migrations.doctor(conn)
    assert rep["pending"] == []
    assert rep["schema_version"] == migrations.SCHEMA_VERSION
