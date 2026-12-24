"""Local service jobs. The caller supplies a worker, never a network destination."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass

from pcp.lp import SERVICES, LPError, select_primary, validate_profile
from pcp.nbl.types import SlotResult


@dataclass(frozen=True)
class JobInput:
    id: int
    service: str
    version: str
    note_id: int
    revision: int
    text: str


class OutcomeUnknown(Exception):
    """The worker cannot determine whether the service completed this job."""


def submit(store, conn, workspace_id, grant, operation, slot_values):
    from pcp.storage import _DomainError

    service_name = str(operation.args[0])
    note_id = store._resolve_id(operation.args[1], slot_values)
    if not grant.can_see_note(note_id):
        raise _DomainError("NOT_FOUND", 404)
    workspace = store._get_workspace_locked(conn, workspace_id)
    if SERVICES not in grant.module_set or "lp" not in workspace.config:
        raise _DomainError("NOT_FOUND", 404)
    profile = validate_profile(workspace.slug, workspace.config["lp"])
    service = next((s for s in profile.services if s.name == service_name and s.version is not None), None)
    if service is None or profile.role != "primary":
        raise _DomainError("NOT_FOUND", 404)
    note = conn.execute(
        "SELECT revision, content FROM notes WHERE workspace_id=? AND id=? AND deleted=0",
        (workspace_id, note_id),
    ).fetchone()
    if note is None:
        raise _DomainError("NOT_FOUND", 404)
    job_id = store._allocate_id(conn, workspace_id, "job")
    conn.execute(
        """INSERT INTO service_jobs
           (workspace_id,id,grant_id,service,service_version,note_id,note_revision,note_text,status)
           VALUES (?,?,?,?,?,?,?,?,'ACCEPTED')""",
        (
            workspace_id,
            job_id,
            grant.id,
            service.name,
            service.version,
            note_id,
            note["revision"],
            note["content"],
        ),
    )
    return (
        SlotResult(
            slot=operation.slot, status="OK", op=operation.op, code="ACCEPTED", target=f"job.{job_id}"
        ),
        ("job", job_id),
        True,
    )


def job_rows(store, grant, job_id):
    if job_id > 2**63 - 1:
        return None
    with closing(store._connect()) as conn:
        row = conn.execute(
            """SELECT service,status,note_id,note_revision,observed_at
               FROM service_jobs WHERE workspace_id=? AND grant_id=? AND id=?""",
            (grant.workspace_id, grant.id, job_id),
        ).fetchone()
    if row is None or not grant.can_see_note(row["note_id"]):
        return None
    rows = [
        f"JOB: job.{job_id} | SERVICE: {row['service']} | STATUS: {row['status']}",
        f"INPUT: note.{row['note_id']} | REVISION: {row['note_revision']}",
    ]
    if row["observed_at"] is not None:
        rows.append(f"OBSERVED_AT: {row['observed_at']}")
    return rows


def run_one(store, workspace_id, handlers):
    """Claim one committed job for a locally configured service, then record its outcome."""
    from pcp.storage import epoch_to_iso

    with closing(store._connect()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        workspace = store._get_workspace_locked(conn, workspace_id)
        if "lp" not in workspace.config:
            conn.execute("ROLLBACK")
            return None
        profile = validate_profile(workspace.slug, workspace.config["lp"])
        try:
            primary = select_primary(profile, workspace.slug)
        except LPError:
            primary = None
        if primary is not profile or profile.role != "primary":
            conn.execute("ROLLBACK")
            return None
        available = {(s.name, s.version) for s in profile.services if s.version is not None}
        for row in conn.execute(
            "SELECT * FROM service_jobs WHERE workspace_id=? AND status='ACCEPTED' ORDER BY id",
            (workspace_id,),
        ):
            key = row["service"], row["service_version"]
            if key not in available or key not in handlers:
                continue
            grant = store._lookup_active_grant_by_id(conn, row["grant_id"], now_ts=store.clock())
            if grant is not None and SERVICES in grant.module_set and grant.can_see_note(row["note_id"]):
                break
        else:
            conn.execute("ROLLBACK")
            return None

        conn.execute(
            "UPDATE service_jobs SET status='RUNNING' WHERE workspace_id=? AND id=?",
            (workspace_id, row["id"]),
        )
        conn.execute("COMMIT")

    job = JobInput(
        row["id"],
        row["service"],
        row["service_version"],
        row["note_id"],
        row["note_revision"],
        row["note_text"],
    )
    try:
        status = "SUCCEEDED" if handlers[key](job) is True else "FAILED"
    except Exception:
        # A worker error does not establish whether the service made a change.
        status = "UNKNOWN"
    with closing(store._connect()) as conn:
        conn.execute(
            """UPDATE service_jobs SET status=?, observed_at=?
               WHERE workspace_id=? AND id=? AND status='RUNNING'""",
            (status, epoch_to_iso(store.clock()), workspace_id, job.id),
        )
    return job.id
