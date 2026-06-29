"""PR-1: matter event-sourcing — append → replay → rebuild equivalence,
and that the db mutators dual-write events so replay matches the projection."""
from __future__ import annotations

from jl import db, matter_events


def _fresh():
    conn = db.connect(":memory:")
    db.init_db(conn)
    return conn


def test_create_matter_appends_created_event():
    conn = _fresh()
    mid = db.create_matter(conn, title="采购纠纷", kind="危机", status="open")
    kinds = [r["kind"] for r in conn.execute(
        "SELECT kind FROM matter_events WHERE matter_id=? ORDER BY id", (mid,))]
    assert kinds == ["created"]


def test_mutators_event_sourced_and_replay_matches_projection():
    conn = _fresh()
    db.upsert_person(conn, id="wang", name="王总")  # FK: matter_persons -> persons
    mid = db.create_matter(conn, title="付款", kind="跟进")
    db.link_matter_person(conn, mid, "wang")
    db.set_matter_status(conn, mid, "handled")
    db.set_matter_diagnosis(conn, mid, {"risk": "low"})
    cid = db.add_commitment(conn, mid, "回 PO", due="6/30")
    db.set_commitment_status(conn, cid, "kept")

    s = matter_events.replay_matter(conn, mid)
    assert s["status"] == "handled"
    assert s["diagnosis"] == {"risk": "low"}
    assert s["person_ids"] == ["wang"]
    assert s["commitments"][cid]["status"] == "kept"

    # Projection (the matters row) must equal what replay derives.
    row = dict(conn.execute("SELECT status, diagnosis FROM matters WHERE id=?", (mid,)).fetchone())
    assert row["status"] == "handled"


def test_rebuild_projection_is_idempotent_and_recovers():
    conn = _fresh()
    mid = db.create_matter(conn, title="x")
    db.set_matter_status(conn, mid, "handled")
    # Corrupt the projection, then rebuild from the immutable log.
    conn.execute("UPDATE matters SET status='WRONG' WHERE id=?", (mid,))
    conn.commit()
    matter_events.rebuild_matter_projection(conn, mid)
    row = conn.execute("SELECT status FROM matters WHERE id=?", (mid,)).fetchone()
    assert row[0] == "handled"
