"""Grant-scoped read views for LP-01, LP-02 and LP-05."""

from __future__ import annotations

import logging
import re
from dataclasses import replace

from pcp.lp import (
    DISCOVERY,
    FEDERATION,
    NAME,
    OBJECT,
    REFERENCE,
    SERVICES,
    LPError,
    ObjectView,
    directory_for,
)
from pcp.v05.projection import ActionCandidate, build_extension_page


def parse(parts):
    if parts == ["lp", "services"]:
        return {"action": "services", "target": ""}
    if len(parts) == 3 and parts[:2] == ["lp", "job"] and re.fullmatch(r"[1-9][0-9]{0,18}", parts[2]):
        return {"action": "job", "target": parts[2]}
    if parts in (["lp", "node"], ["lp", "directory"]):
        return {"action": parts[1], "target": ""}
    if len(parts) == 3 and parts[1] in ("resolve", "record"):
        ref = parts[2]
        if (
            re.fullmatch(OBJECT, ref)
            if parts[1] == "record"
            else REFERENCE.fullmatch(ref) or re.fullmatch(NAME, ref)
        ):
            return {"action": parts[1], "target": ref}
    return None


def render_lp(*, store, cap, action, target, base_b, settings, token_fn, reader_mode):
    now = store.clock()
    result = store.read_entry_snapshot(cap, protocol_version="0.5", run_application=False)
    if not result:
        return None
    grant, snap = result
    permission = {"node": DISCOVERY, "record": DISCOVERY, "services": SERVICES, "job": SERVICES}.get(
        action, FEDERATION
    )
    if permission not in grant.module_set:
        return None
    ws = snap.workspace
    directory = directory_for(ws, grant, now)
    record = directory.local
    candidates = []
    status = 200
    partial = False

    def local_object(kind, number):
        if number > 2**63 - 1:
            return None
        found = store.read_object(cap, kind, number, protocol_version="0.5")
        if not found or found[2] is None or found[1].workspace.version != ws.version:
            return None
        item = found[2]
        if kind == "note":
            return ObjectView(type=kind, id=number, revision=item.revision, text=item.content)
        if kind == "task":
            return ObjectView(
                type=kind,
                id=number,
                revision=item.revision,
                text=item.title,
                status=item.status,
            )
        return ObjectView(
            type=kind,
            id=number,
            revision=1 + int(item.status == "CLAIMED"),
            text=item.content,
            status=item.status,
        )

    try:
        if action == "services":
            rows = ["SERVICES:", "INPUT: ID.note"] + [
                "SERVICE: " + service.model_dump_json(exclude_none=True)
                for service in record.services
                if service.version is not None
            ]
        elif action == "job":
            from pcp.jobs import job_rows

            rows = job_rows(store, grant, int(target))
            if rows is None:
                return None
        elif action == "node":
            rows = ["LP_RECORD: " + record.model_dump_json(), *record.rows()]
        elif action == "directory":
            rows = [f"DIRECTORY: {record.directory}"]
            for index, name in enumerate(directory.members()):
                try:
                    current = directory.resolve(name)
                except LPError as exc:
                    rows.append(f"WORKSPACE: {name} | CODE: {exc.code}")
                    partial = True
                    if exc.code == "AUTHORITY_CONFLICT":
                        status = 409
                    continue
                rows.extend(["", *current.rows()[1:]])
                candidates.append(
                    ActionCandidate(
                        f"RESOLVE_{index + 1}",
                        f"Verify {name}",
                        "READ",
                        route=f"/lp/resolve/{name}",
                        priority=2,
                        rule_order=index,
                    )
                )
        else:
            ref = REFERENCE.fullmatch(target)
            if ref:
                resolved = directory.resolve_object(ref["workspace"], ref[2], int(ref[3]), local_object)
                rows = [
                    "LP_RECORD: " + resolved.record.model_dump_json(),
                    *resolved.record.rows(),
                    f"REFERENCE: {resolved.record.workspace}:{ref[2]}.{ref[3]}",
                    *resolved.object.rows(),
                ]
            else:
                rows = ["RESULT: OK | CODE: RESOLVED", *directory.resolve(target).rows()]
    except LPError as exc:
        status = 409 if exc.code == "AUTHORITY_CONFLICT" else 404
        rows = [f"RESULT: ERROR | CODE: {exc.code}"]
        partial = True
    if not store.grant_is_active(grant.id, now_ts=store.clock()):
        return None
    page = build_extension_page(
        title="LP " + action,
        scope="LP 0.1",
        grant=grant,
        ws=ws,
        rows=rows,
        candidates=candidates,
        base_b=base_b,
        settings=settings,
        now_ts=now,
        token_fn=token_fn,
        reader_mode=reader_mode,
        partial=partial,
    )
    logging.getLogger("pcp.lp").info(
        "LP_VIEW node=%s grant=%d action=%s status=%d", record.node, grant.id, action, status
    )
    return replace(page, http_status=status)
