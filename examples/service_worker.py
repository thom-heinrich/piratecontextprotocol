"""Run an LP-05 job offline, or handle one short_note job in a named workspace."""

from __future__ import annotations

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from pcp.config import Settings
from pcp.identifiers import generate_nonce
from pcp.jobs import JobInput, job_rows, run_one
from pcp.lp import DISCOVERY, SERVICES
from pcp.nbl.compiler import compile_program
from pcp.storage import Storage


def short_note(job: JobInput) -> bool:
    """Example local service. Never execute or print the note."""
    return len(job.text) <= 80


HANDLERS = {("short_note", "1"): short_note}


def demo(path: Path):
    store = Storage(path)
    profile = {
        "workspace": "workshop",
        "directory": "urn:pcp:workshop",
        "node": "local",
        "role": "primary",
        "epoch": 1,
        "services": [
            {
                "name": "short_note",
                "description": "Check whether a note fits in 80 characters",
                "version": "1",
                "output_schema": {"type": "boolean"},
            }
        ],
    }
    ws = store.create_workspace(slug="workshop", name="Job demo", config={"lp": profile})
    cap, grant = store.create_grant(
        ws.id,
        protocol_version="0.5",
        modules=("core.read", "core.write", "nbl.batch", "std.note", DISCOVERY, SERVICES),
    )
    program = b"note/add/Meet%20at%20noon/--/job/submit/short_note/@1"
    plan = compile_program(program, grant.allowed_registry()).plan
    if plan is None:
        raise RuntimeError("The demo batch could not be compiled")
    result = store.execute_batch(
        cap=cap, nonce=generate_nonce(), program_bytes=program, plan=plan, protocol_version="0.5"
    )
    if result.result != "OK":
        raise RuntimeError(result.code)
    job_id = int(result.slots[-1].target.split(".")[1])
    print(job_rows(store, grant, job_id)[0])
    if run_one(store, ws.id, HANDLERS) != job_id:
        raise RuntimeError("The worker could not claim the job")
    print(job_rows(store, grant, job_id)[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace", help="Process one queued job using PCP_DB_PATH instead of the temporary demo"
    )
    args = parser.parse_args()
    if not args.workspace:
        with TemporaryDirectory() as folder:
            demo(Path(folder) / "demo.db")
        return
    path = Path(Settings.from_env().db_path)
    if not path.is_file():
        parser.error("Set PCP_DB_PATH to the server's existing database")
    store = Storage(path)
    ws = store.get_workspace_by_slug(args.workspace)
    if ws is None:
        parser.error("Workspace not found")
    number = run_one(store, ws.id, HANDLERS)
    print("No eligible short_note job" if number is None else f"Processed job.{number}")


if __name__ == "__main__":
    main()
