"""Event-sourcing for 事(matters): append-only log + projection rebuild (PR-1).

matter_events is the SOURCE OF TRUTH; the `matters` row (+ commitments) is a
cached projection that is always re-derivable by replay_matter(). Mutations
append an event AND update the projection in the same transaction; if the
projection is ever suspect, rebuild_matter_projection() folds the log back in.

Iron law (mirrors OpenClaw agent-run-terminal-outcome / Open IM 白皮书 §matter):
  **日志不可变,状态可重算** — never mutate history to change state; append an event.
"""
from __future__ import annotations

import json
import time

EVENT_KINDS = {
    "created",
    "status_changed",
    "diagnosis_set",
    "person_linked",
    "conversation_linked",
    "commitment_added",
    "commitment_resolved",
}


def _now() -> int:
    return int(time.time())


def append_matter_event(conn, matter_id, kind, *, actor="", detail=None) -> int:
    """Append one immutable matter event. Callers append within the same txn as
    their projection update so the log and the cached `matters` row stay in step."""
    if kind not in EVENT_KINDS:
        raise ValueError(f"unknown matter event kind: {kind!r}")
    cur = conn.execute(
        "INSERT INTO matter_events (matter_id, ts, kind, actor, detail) VALUES (?,?,?,?,?)",
        (matter_id, _now(), kind, actor, json.dumps(detail or {}, ensure_ascii=False)),
    )
    return cur.lastrowid


def replay_matter(conn, matter_id) -> dict:
    """Fold the event log into the current projected state (pure, no writes)."""
    state: dict = {
        "id": matter_id,
        "status": "open",
        "diagnosis": {},
        "person_ids": [],
        "conversation_ids": [],
        "commitments": {},  # commitment_id -> {text, due, status}
    }
    rows = conn.execute(
        "SELECT kind, ts, detail FROM matter_events WHERE matter_id=? ORDER BY id",
        (matter_id,),
    ).fetchall()
    for r in rows:
        kind = r["kind"]
        d = json.loads(r["detail"] or "{}")
        if kind in ("created", "status_changed"):
            state["status"] = d.get("status", state["status"])
            if kind == "created" and isinstance(d.get("diagnosis"), dict):
                state["diagnosis"] = d["diagnosis"]
        elif kind == "diagnosis_set":
            state["diagnosis"] = d.get("diagnosis", state["diagnosis"])
        elif kind == "person_linked":
            pid = d.get("person_id")
            if pid and pid not in state["person_ids"]:
                state["person_ids"].append(pid)
        elif kind == "conversation_linked":
            cid = d.get("conversation_id")
            if cid is not None and cid not in state["conversation_ids"]:
                state["conversation_ids"].append(cid)
        elif kind == "commitment_added":
            state["commitments"][d.get("commitment_id")] = {
                "text": d.get("text", ""), "due": d.get("due", ""), "status": "open",
            }
        elif kind == "commitment_resolved":
            c = state["commitments"].get(d.get("commitment_id"))
            if c:
                c["status"] = d.get("status", "kept")
    return state


def rebuild_matter_projection(conn, matter_id) -> None:
    """Re-derive the `matters` row from the event log (状态可重算 self-heal)."""
    s = replay_matter(conn, matter_id)
    conn.execute(
        "UPDATE matters SET status=?, diagnosis=?, updated_at=? WHERE id=?",
        (s["status"], json.dumps(s["diagnosis"], ensure_ascii=False), _now(), matter_id),
    )


def rebuild_all_matter_projections(conn) -> int:
    ids = [r[0] for r in conn.execute("SELECT id FROM matters").fetchall()]
    for mid in ids:
        rebuild_matter_projection(conn, mid)
    conn.commit()
    return len(ids)
