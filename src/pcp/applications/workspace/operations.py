"""Standard note, task, memory, board and ticket handlers."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from pcp.nbl.types import Operation, SlotResult

if TYPE_CHECKING:
    from pcp.storage import GrantRecord, NoteRecord, Storage


def execute(
    store: Storage,
    conn: sqlite3.Connection,
    *,
    ws_id: int,
    grant: GrantRecord,
    op: Operation,
    slot_values: dict[int, tuple[str, int]],
    now_ts: float,
    now_iso: str,
) -> tuple[SlotResult, tuple[str, int] | None, bool]:
    from pcp.storage import _DomainError, epoch_to_iso, generate_ticket

    name = op.op

    if name == "job/submit":
        from pcp.jobs import submit

        return submit(store, conn, ws_id, grant, op, slot_values)

    # ── std.note ────────────────────────────────────────────────────
    if name == "note/add":
        text = str(op.args[0])
        nid = store._allocate_id(conn, ws_id, "note")
        conn.execute(
            """
            INSERT INTO notes (workspace_id, id, content, revision, deleted, created_at, updated_at)
            VALUES (?, ?, ?, 1, 0, ?, ?)
            """,
            (ws_id, nid, text, now_iso, now_iso),
        )
        return (
            SlotResult(slot=op.slot, status="OK", op=name, code="NOTE_CREATED", target=f"note.{nid}"),
            ("note", nid),
            True,
        )

    if name == "note/read":
        nid = store._resolve_id(op.args[0], slot_values)
        if not grant.can_see_note(nid):
            raise _DomainError("NOT_FOUND", 404, target=f"note.{nid}")
        row = conn.execute(
            "SELECT * FROM notes WHERE workspace_id = ? AND id = ? AND deleted = 0",
            (ws_id, nid),
        ).fetchone()
        if row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"note.{nid}")
        note = store._row_to_note(row)
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="NOTE_READ",
                target=f"note.{nid}",
                data=note,
            ),
            ("note", nid),
            False,
        )

    if name == "note/search":
        query = str(op.args[0])
        needle = query.casefold()
        rows = conn.execute(
            "SELECT * FROM notes WHERE workspace_id = ? AND deleted = 0 ORDER BY id DESC",
            (ws_id,),
        ).fetchall()
        matched: list[NoteRecord] = []
        more = False
        for r in rows:
            nid_val = int(r["id"])
            if not grant.can_see_note(nid_val):
                continue
            if needle in str(r["content"]).casefold():
                if len(matched) < 5:
                    matched.append(store._row_to_note(r))
                else:
                    more = True
                    break
        ids_str = ",".join(f"note.{n.id}" for n in matched) if matched else "none"
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="SEARCH_RESULT",
                target=ids_str,
                meta={"more": "true" if more else "false"},
                data=matched,
            ),
            None,
            False,
        )

    if name == "note/stage_delete":
        nid = store._resolve_id(op.args[0], slot_values)
        if not grant.can_see_note(nid):
            raise _DomainError("NOT_FOUND", 404, target=f"note.{nid}")
        row = conn.execute(
            "SELECT * FROM notes WHERE workspace_id = ? AND id = ? AND deleted = 0",
            (ws_id, nid),
        ).fetchone()
        if row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"note.{nid}")
        note = store._row_to_note(row)
        tid = generate_ticket()
        expires_at = now_ts + store.confirm_ttl_seconds
        expires_iso = epoch_to_iso(expires_at)
        conn.execute(
            """
            INSERT INTO tickets (
                id, workspace_id, grant_id, target_type, target_id,
                target_revision, status, created_at, expires_at
            ) VALUES (?, ?, ?, 'note', ?, ?, 'STAGED', ?, ?)
            """,
            (tid, ws_id, grant.id, note.id, note.revision, now_iso, expires_at),
        )
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="DELETE_STAGED",
                target=tid,
                meta={
                    "target": f"note.{note.id}",
                    "rev": str(note.revision),
                    "expires": expires_iso,
                },
                data={"ticket": tid, "note": note, "expires": expires_iso},
            ),
            None,
            False,
        )

    # ── std.task ────────────────────────────────────────────────────
    if name == "task/add":
        title = str(op.args[0])
        prio = str(op.kwargs.get("prio", "normal"))
        due = op.kwargs.get("due")
        ref_type, ref_id = store._resolve_ref(op.kwargs.get("ref"), slot_values)
        if ref_type is not None and ref_id is not None:
            store._verify_ref_exists(conn, ws_id, ref_type, ref_id, grant=grant)
        tid = store._allocate_id(conn, ws_id, "task")
        conn.execute(
            """
            INSERT INTO tasks (
                workspace_id, id, title, status, prio, due,
                ref_type, ref_id, revision, deleted, created_at
            ) VALUES (?, ?, ?, 'OPEN', ?, ?, ?, ?, 1, 0, ?)
            """,
            (ws_id, tid, title, prio, due, ref_type, ref_id, now_iso),
        )
        meta: dict[str, str] = {}
        if ref_type is not None and ref_id is not None:
            meta["ref"] = f"{ref_type}.{ref_id}"
        if prio != "normal":
            meta["prio"] = prio
        if due:
            meta["due"] = str(due)
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="TASK_CREATED",
                target=f"task.{tid}",
                meta=meta,
            ),
            ("task", tid),
            True,
        )

    if name == "task/read":
        tid = store._resolve_id(op.args[0], slot_values)
        if not grant.can_see_task(tid):
            raise _DomainError("NOT_FOUND", 404, target=f"task.{tid}")
        row = conn.execute(
            "SELECT * FROM tasks WHERE workspace_id = ? AND id = ? AND deleted = 0",
            (ws_id, tid),
        ).fetchone()
        if row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"task.{tid}")
        task = store._row_to_task(conn, row, grant)
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="TASK_READ",
                target=f"task.{tid}",
                data=task,
            ),
            ("task", tid),
            False,
        )

    if name == "task/done":
        tid = store._resolve_id(op.args[0], slot_values)
        if not grant.can_see_task(tid):
            raise _DomainError("NOT_FOUND", 404, target=f"task.{tid}")
        row = conn.execute(
            "SELECT * FROM tasks WHERE workspace_id = ? AND id = ? AND deleted = 0",
            (ws_id, tid),
        ).fetchone()
        if row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"task.{tid}")
        if int(row["managed"]):
            raise _DomainError("LEASE_REQUIRED", 409, target=f"task.{tid}", error_target=("task", tid))
        if str(row["status"]) == "DONE":
            return (
                SlotResult(
                    slot=op.slot,
                    status="OK",
                    op=name,
                    code="UNCHANGED",
                    target=f"task.{tid}",
                ),
                ("task", tid),
                False,
            )
        conn.execute(
            """
            UPDATE tasks SET status = 'DONE', completed_at = ?, revision = revision + 1
            WHERE workspace_id = ? AND id = ?
            """,
            (now_iso, ws_id, tid),
        )
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="TASK_COMPLETED",
                target=f"task.{tid}",
            ),
            ("task", tid),
            True,
        )

    # ── lp.tasks (Rev. 4 §28, LP-04) ────────────────────────────────
    if name == "work/add":
        title = str(op.args[0])
        prio = str(op.kwargs.get("prio", "normal"))
        due = op.kwargs.get("due")
        ref_type, ref_id = store._resolve_ref(op.kwargs.get("ref"), slot_values)
        if ref_type is not None and ref_id is not None:
            store._verify_ref_exists(conn, ws_id, ref_type, ref_id, grant=grant)
        tid = store._allocate_id(conn, ws_id, "task")
        conn.execute(
            """
            INSERT INTO tasks (
                workspace_id, id, title, status, prio, due,
                ref_type, ref_id, revision, deleted, created_at, managed, generation
            ) VALUES (?, ?, ?, 'OPEN', ?, ?, ?, ?, 1, 0, ?, 1, 0)
            """,
            (ws_id, tid, title, prio, due, ref_type, ref_id, now_iso),
        )
        meta: dict[str, str] = {"managed": "true", "generation": "0"}
        if ref_type is not None and ref_id is not None:
            meta["ref"] = f"{ref_type}.{ref_id}"
        if prio != "normal":
            meta["prio"] = prio
        if due:
            meta["due"] = str(due)
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="TASK_CREATED",
                target=f"task.{tid}",
                meta=meta,
            ),
            ("task", tid),
            True,
        )

    if name in ("work/claim", "work/renew", "work/release", "work/finish"):
        return _execute_lease_op(
            store,
            conn,
            ws_id=ws_id,
            grant=grant,
            op=op,
            slot_values=slot_values,
            now_ts=now_ts,
            now_iso=now_iso,
        )

    # ── std.memory ──────────────────────────────────────────────────
    if name == "mem/set":
        key = str(op.args[0])
        text = str(op.args[1])
        if not grant.can_see_memory(key):
            raise _DomainError("NOT_FOUND", 404, target=f"mem.{key}")
        row = conn.execute(
            "SELECT MAX(revision) AS max_rev FROM memory_revisions WHERE workspace_id = ? AND key = ?",
            (ws_id, key),
        ).fetchone()
        next_rev = int(row["max_rev"] or 0) + 1
        conn.execute(
            """
            INSERT INTO memory_revisions (workspace_id, key, revision, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ws_id, key, next_rev, text, now_iso),
        )
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="MEMORY_APPENDED",
                target=f"mem.{key}",
                meta={"rev": str(next_rev)},
            ),
            None,
            True,
        )

    if name == "mem/read":
        key = str(op.args[0])
        if not grant.can_see_memory(key):
            raise _DomainError("NOT_FOUND", 404, target=f"mem.{key}")
        row = conn.execute(
            """
            SELECT * FROM memory_revisions
            WHERE workspace_id = ? AND key = ?
            ORDER BY revision DESC LIMIT 1
            """,
            (ws_id, key),
        ).fetchone()
        if row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"mem.{key}")
        mem = store._row_to_memory(row)
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="MEMORY_READ",
                target=f"mem.{key}",
                meta={"rev": str(mem.revision)},
                data=mem,
            ),
            None,
            False,
        )

    # ── std.board (dd) ──────────────────────────────────────────────
    if name == "dd/post":
        text = str(op.args[0])
        ref_type, ref_id = store._resolve_ref(op.kwargs.get("ref"), slot_values)
        if ref_type is not None and ref_id is not None:
            store._verify_ref_exists(conn, ws_id, ref_type, ref_id, grant=grant)
        did = store._allocate_id(conn, ws_id, "dd")
        conn.execute(
            """
            INSERT INTO board_posts (
                workspace_id, id, content, status, parent_id, ref_type, ref_id, deleted, created_at
            ) VALUES (?, ?, ?, 'OPEN', NULL, ?, ?, 0, ?)
            """,
            (ws_id, did, text, ref_type, ref_id, now_iso),
        )
        meta = {"ref": f"{ref_type}.{ref_id}"} if (ref_type and ref_id) else {}
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="DD_POSTED",
                target=f"dd.{did}",
                meta=meta,
            ),
            ("dd", did),
            True,
        )

    if name == "dd/read":
        did = store._resolve_id(op.args[0], slot_values)
        if not grant.can_see_dd(did):
            raise _DomainError("NOT_FOUND", 404, target=f"dd.{did}")
        row = conn.execute(
            "SELECT * FROM board_posts WHERE workspace_id = ? AND id = ? AND deleted = 0",
            (ws_id, did),
        ).fetchone()
        if row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"dd.{did}")
        post = store._row_to_board(conn, row, grant)
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="DD_READ",
                target=f"dd.{did}",
                data=post,
            ),
            ("dd", did),
            False,
        )

    if name == "dd/claim":
        did = store._resolve_id(op.args[0], slot_values)
        if not grant.can_see_dd(did):
            raise _DomainError("NOT_FOUND", 404, target=f"dd.{did}")
        row = conn.execute(
            "SELECT id, status FROM board_posts WHERE workspace_id = ? AND id = ? AND deleted = 0",
            (ws_id, did),
        ).fetchone()
        if row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"dd.{did}")
        cur = conn.execute(
            """
            UPDATE board_posts
            SET status = 'CLAIMED', claimed_by_grant_id = ?, claimed_at = ?
            WHERE workspace_id = ? AND id = ? AND deleted = 0 AND status = 'OPEN'
            """,
            (grant.id, now_iso, ws_id, did),
        )
        if cur.rowcount == 0:
            raise _DomainError("CLAIM_CONFLICT", 409, target=f"dd.{did}", error_target=("dd", did))
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="DD_CLAIMED",
                target=f"dd.{did}",
            ),
            ("dd", did),
            True,
        )

    if name == "dd/reply":
        parent_id = store._resolve_id(op.args[0], slot_values)
        text = str(op.args[1])
        if not grant.can_see_dd(parent_id):
            raise _DomainError("NOT_FOUND", 404, target=f"dd.{parent_id}")
        parent_row = conn.execute(
            "SELECT id FROM board_posts WHERE workspace_id = ? AND id = ? AND deleted = 0",
            (ws_id, parent_id),
        ).fetchone()
        if parent_row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"dd.{parent_id}")
        ref_type, ref_id = store._resolve_ref(op.kwargs.get("ref"), slot_values)
        if ref_type is not None and ref_id is not None:
            store._verify_ref_exists(conn, ws_id, ref_type, ref_id, grant=grant)
        did = store._allocate_id(conn, ws_id, "dd")
        conn.execute(
            """
            INSERT INTO board_posts (
                workspace_id, id, content, status, parent_id, ref_type, ref_id, deleted, created_at
            ) VALUES (?, ?, ?, 'OPEN', ?, ?, ?, 0, ?)
            """,
            (ws_id, did, text, parent_id, ref_type, ref_id, now_iso),
        )
        meta = {"parent": f"dd.{parent_id}"}
        if ref_type and ref_id:
            meta["ref"] = f"{ref_type}.{ref_id}"
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="DD_REPLIED",
                target=f"dd.{did}",
                meta=meta,
            ),
            ("dd", did),
            True,
        )

    # ── std.ticket ──────────────────────────────────────────────────
    if name in ("ticket/confirm", "ticket/cancel"):
        tid = str(op.args[0])
        trow = conn.execute(
            "SELECT * FROM tickets WHERE id = ? AND workspace_id = ? AND grant_id = ?",
            (tid, ws_id, grant.id),
        ).fetchone()
        if trow is None:
            raise _DomainError("NOT_FOUND", 404, target=tid)

        target_id = int(trow["target_id"])
        visible_target: tuple[str, int] | None = None
        if grant.can_see_note(target_id):
            active_row = conn.execute(
                "SELECT id FROM notes WHERE workspace_id = ? AND id = ? AND deleted = 0",
                (ws_id, target_id),
            ).fetchone()
            if active_row is not None:
                visible_target = ("note", target_id)

        tstatus = str(trow["status"])
        if tstatus == "USED":
            raise _DomainError("TICKET_USED", 409, target=tid, error_target=visible_target)
        if tstatus == "CANCELLED":
            raise _DomainError("TICKET_CANCELLED", 409, target=tid, error_target=visible_target)

        # Strict expiry check: require now < expires_at (§7.1: at exact 60s expired!)
        if now_ts >= float(trow["expires_at"]):
            raise _DomainError("TICKET_EXPIRED", 410, target=tid, error_target=visible_target)

        # Both terminal operations: check target revision & active status
        expected_rev = int(trow["target_revision"])
        nrow = conn.execute(
            "SELECT revision, deleted FROM notes WHERE workspace_id = ? AND id = ?",
            (ws_id, target_id),
        ).fetchone()
        if (
            nrow is None
            or int(nrow["deleted"]) != 0
            or int(nrow["revision"]) != expected_rev
            or not grant.can_see_note(target_id)
        ):
            raise _DomainError(
                "TARGET_CHANGED",
                409,
                target=f"note.{target_id}",
                error_target=visible_target,
            )

        if name == "ticket/cancel":
            conn.execute(
                "UPDATE tickets SET status = 'CANCELLED', resolved_at = ? WHERE id = ?",
                (now_iso, tid),
            )
            return (
                SlotResult(
                    slot=op.slot,
                    status="OK",
                    op=name,
                    code="TICKET_CANCELLED",
                    target=tid,
                    meta={"target": f"note.{target_id}"},
                ),
                None,
                False,
            )

        conn.execute(
            "UPDATE notes SET deleted = 1, deleted_at = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
            (now_iso, now_iso, ws_id, target_id),
        )
        conn.execute(
            "UPDATE tickets SET status = 'USED', resolved_at = ? WHERE id = ?",
            (now_iso, tid),
        )
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="NOTE_DELETED",
                target=f"note.{target_id}",
            ),
            None,
            True,
        )

    raise _DomainError("UNKNOWN_OP", 422)


def _managed_task_row(
    store,
    conn: sqlite3.Connection,
    ws_id: int,
    grant: GrantRecord,
    tid: int,
):
    from pcp.storage import _DomainError

    if not grant.can_see_task(tid):
        raise _DomainError("NOT_FOUND", 404, target=f"task.{tid}")
    row = conn.execute(
        "SELECT * FROM tasks WHERE workspace_id = ? AND id = ? AND deleted = 0",
        (ws_id, tid),
    ).fetchone()
    if row is None:
        raise _DomainError("NOT_FOUND", 404, target=f"task.{tid}")
    if not int(row["managed"]):
        raise _DomainError("LEASE_REQUIRED", 409, target=f"task.{tid}", error_target=("task", tid))
    return row


def _lease_is_current(row, grant: GrantRecord, now_ts: float) -> bool:
    """§28.2: a lease is current while now is strictly earlier than expiry."""
    if str(row["status"]) != "LEASED":
        return False
    if row["lease_grant_id"] is None or int(row["lease_grant_id"]) != grant.id:
        return False
    return row["lease_expires_at"] is not None and now_ts < float(row["lease_expires_at"])


def _execute_lease_op(
    store,
    conn: sqlite3.Connection,
    *,
    ws_id: int,
    grant: GrantRecord,
    op: Operation,
    slot_values: dict[int, tuple[str, int]],
    now_ts: float,
    now_iso: str,
):
    """LP-04 work/claim, work/renew, work/release, work/finish at the authority (§28)."""
    from pcp.storage import _DomainError, epoch_to_iso

    name = op.op
    tid = store._resolve_id(op.args[0], slot_values)
    row = _managed_task_row(store, conn, ws_id, grant, tid)
    target = f"task.{tid}"
    generation = int(row["generation"])

    if name == "work/claim":
        leased = row["lease_expires_at"] is not None and now_ts < float(row["lease_expires_at"])
        if str(row["status"]) == "DONE" or (str(row["status"]) == "LEASED" and leased):
            raise _DomainError("CLAIM_CONFLICT", 409, target=target, error_target=("task", tid))
        next_gen = generation + 1
        expires_at = now_ts + store.lease_seconds
        cur = conn.execute(
            """
            UPDATE tasks
            SET status = 'LEASED', generation = ?, lease_grant_id = ?,
                lease_expires_at = ?, revision = revision + 1
            WHERE workspace_id = ? AND id = ? AND generation = ? AND deleted = 0
            """,
            (next_gen, grant.id, expires_at, ws_id, tid, generation),
        )
        if cur.rowcount == 0:
            raise _DomainError("CLAIM_CONFLICT", 409, target=target, error_target=("task", tid))
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="WORK_CLAIMED",
                target=target,
                meta={"generation": str(next_gen), "expires": epoch_to_iso(expires_at)},
            ),
            ("task", tid),
            True,
        )

    # Renew, release and finish all require the caller's current lease and generation.
    if not _lease_is_current(row, grant, now_ts) or generation != int(op.args[1]):
        raise _DomainError("STALE_LEASE", 409, target=target, error_target=("task", tid))

    if name == "work/renew":
        expires_at = now_ts + store.lease_seconds
        conn.execute(
            """
            UPDATE tasks SET lease_expires_at = ?, revision = revision + 1
            WHERE workspace_id = ? AND id = ? AND generation = ? AND deleted = 0
            """,
            (expires_at, ws_id, tid, generation),
        )
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="WORK_RENEWED",
                target=target,
                meta={"generation": str(generation), "expires": epoch_to_iso(expires_at)},
            ),
            ("task", tid),
            True,
        )

    if name == "work/release":
        conn.execute(
            """
            UPDATE tasks
            SET status = 'OPEN', lease_grant_id = NULL, lease_expires_at = NULL,
                revision = revision + 1
            WHERE workspace_id = ? AND id = ? AND generation = ? AND deleted = 0
            """,
            (ws_id, tid, generation),
        )
        return (
            SlotResult(
                slot=op.slot,
                status="OK",
                op=name,
                code="WORK_RELEASED",
                target=target,
                meta={"generation": str(generation)},
            ),
            ("task", tid),
            True,
        )

    note_id = store._resolve_id(op.args[2], slot_values)
    if not grant.can_see_note(note_id):
        raise _DomainError("NOT_FOUND", 404, target=f"note.{note_id}")
    note_row = conn.execute(
        "SELECT id FROM notes WHERE workspace_id = ? AND id = ? AND deleted = 0",
        (ws_id, note_id),
    ).fetchone()
    if note_row is None:
        raise _DomainError("NOT_FOUND", 404, target=f"note.{note_id}")
    conn.execute(
        """
        UPDATE tasks
        SET status = 'DONE', completed_at = ?, result_note_id = ?,
            lease_grant_id = NULL, lease_expires_at = NULL, revision = revision + 1
        WHERE workspace_id = ? AND id = ? AND generation = ? AND deleted = 0
        """,
        (now_iso, note_id, ws_id, tid, generation),
    )
    return (
        SlotResult(
            slot=op.slot,
            status="OK",
            op=name,
            code="WORK_FINISHED",
            target=target,
            meta={"generation": str(generation), "result": f"note.{note_id}"},
        ),
        ("task", tid),
        True,
    )
