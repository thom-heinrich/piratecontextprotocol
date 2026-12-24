"""Grant-scoped summaries of committed workspace operations."""

from __future__ import annotations

from dataclasses import dataclass

from pcp.nbl.registry import LP_EXTENSION_REGISTRY, STANDARD_REGISTRY
from pcp.nbl.types import SlotResult
from pcp.storage import GrantRecord, Storage, WorkspaceRecord


@dataclass(frozen=True)
class HistoryEntry:
    cursor: int
    at: str
    state: int
    grant_label: str | None
    claimed_by: str | None
    operations: tuple[str, ...]


def _visible_change(grant: GrantRecord, slot: SlotResult) -> str | None:
    """Never project a raw receipt, ticket ID, error or a hidden slot count."""
    spec = STANDARD_REGISTRY.get(slot.op) or LP_EXTENSION_REGISTRY.get(slot.op)
    if slot.status != "OK" or spec is None or spec.access != "write":
        return None
    if grant.scope.allowed_ops is not None and slot.op not in grant.scope.allowed_ops:
        return None
    target = slot.meta.get("target", slot.target)
    kind, _, key = target.partition(".")
    if kind == "mem":
        visible = grant.can_see_memory(key)
    else:
        visible = key.isdigit() and grant.can_see_object(kind, int(key))
    return f"{slot.code} {target}" if visible else None


def read_history(
    store: Storage,
    cap: str,
    before: int | None,
    limit: int = 5,
) -> tuple[GrantRecord, WorkspaceRecord, list[HistoryEntry], int | None] | None:
    conn = store._connect()
    try:
        conn.execute("BEGIN")
        grant = store._lookup_active_grant(conn, cap, now_ts=store.clock(), protocol_version="0.5")
        if grant is None or "core.history" not in grant.module_set:
            return None
        ws = store._get_workspace_locked(conn, grant.workspace_id)
        entries: list[HistoryEntry] = []
        rows = conn.execute(
            "SELECT * FROM receipts WHERE workspace_id=? AND history_id < ? ORDER BY history_id DESC",
            (ws.id, before if before is not None else 2**63 - 1),
        )
        for row in rows:
            rec = store._row_to_receipt(row)
            ops = tuple(text for slot in rec.slots if (text := _visible_change(grant, slot)))
            if not ops:
                continue
            if len(entries) == limit:
                return grant, ws, entries, entries[-1].cursor
            entries.append(
                HistoryEntry(
                    rec.history_id,
                    rec.at_utc,
                    rec.executed_state,
                    rec.grant_label,
                    rec.claimed_by,
                    ops,
                )
            )
        return grant, ws, entries, None
    finally:
        conn.close()
