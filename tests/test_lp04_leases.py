"""LP-04 (Rev. 4 §28): distributed task ownership with generation-checked leases.

F06 (competing claims) and F07 (late worker cannot complete a reassigned task),
plus renew / release / expiry and the managed-task boundary against task/done.
"""

from __future__ import annotations

import concurrent.futures
from pathlib import Path

from conftest import ManualClock
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.config import Settings
from pcp.nbl.registry import ALL_BASIC_V05_MODULES
from pcp.storage import Storage

LP_TASKS_MODULES = ALL_BASIC_V05_MODULES + ("lp.tasks",)


def _make_env(tmp_path: Path):
    clock = ManualClock(1_797_768_000.0)  # 2026-12-20T12:00:00Z
    db_path = tmp_path / "lp04.db"
    settings = Settings(
        db_path=db_path,
        public_base_origin="https://node.example",
        mount_prefix="/pcp/0.4",
        mount_prefix_v05="/pcp/0.5",
        max_url_bytes=2000,
        max_batch_ops=10,
        max_text_bytes=1024,
        confirm_ttl_seconds=60,
        busy_timeout_ms=250,
        preview_guard=True,
        x_robots_tag="noindex, noarchive",
    )
    store = Storage(db_path, confirm_ttl_seconds=60, busy_timeout_ms=250, clock=clock)
    ws = store.seed_nordlicht_v05_workspace(slug="nordlicht", initial_version=5)
    cap_a, grant_a = store.create_grant(
        ws.id, label="worker-a", modules=LP_TASKS_MODULES, protocol_version="0.5"
    )
    cap_b, grant_b = store.create_grant(
        ws.id, label="worker-b", modules=LP_TASKS_MODULES, protocol_version="0.5"
    )
    client = TestClient(create_app(settings=settings, storage=store))
    return {
        "clock": clock,
        "settings": settings,
        "store": store,
        "ws": ws,
        "client": client,
        "cap_a": cap_a,
        "grant_a": grant_a,
        "cap_b": cap_b,
        "grant_b": grant_b,
        "base_a": f"/pcp/0.5/{cap_a}",
        "base_b": f"/pcp/0.5/{cap_b}",
    }


def _run(store, cap: str, nonce: str, program: str, grant):
    from pcp.nbl.compiler import compile_program

    data = program.encode("utf-8")
    plan = compile_program(data, grant.allowed_registry()).plan
    return store.execute_batch(cap=cap, nonce=nonce, program_bytes=data, plan=plan)


def _get(url: str, nonce: str, program: str):
    from urllib.parse import quote

    return url + "/n/" + nonce + "/b/" + quote(program, safe="/=@%")


def _task_row(store, task_id: int):
    conn = store._connect()
    try:
        return conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    finally:
        conn.close()


def test_f06_competing_claims_exactly_one_succeeds(tmp_path: Path):
    env = _make_env(tmp_path)
    store = env["store"]
    r = _run(store, env["cap_a"], "LP04ADD000000001", "work/add/Price%20check", env["grant_a"])
    assert r.http_status == 200 and r.code == "BATCH_EXECUTED", r
    task_id = int(r.slots[0].target.split(".")[1])

    claim = "work/claim/" + str(task_id)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(_run, store, env["cap_a"], "LP04CLMA0000001", claim, env["grant_a"])
        fb = pool.submit(_run, store, env["cap_b"], "LP04CLMB0000001", claim, env["grant_b"])
        res = [fa.result(), fb.result()]
    assert sorted((x.http_status, x.code) for x in res) == [
        (200, "BATCH_EXECUTED"),
        (409, "CLAIM_CONFLICT"),
    ]
    row = _task_row(store, task_id)
    assert int(row["generation"]) == 1
    assert int(row["lease_grant_id"]) in (env["grant_a"].id, env["grant_b"].id)
    assert row["lease_expires_at"] == env["clock"]() + 120


def test_f07_late_finish_leaves_new_assignment_intact(tmp_path: Path):
    env = _make_env(tmp_path)
    store = env["store"]
    clock = env["clock"]
    client = env["client"]
    base_a, base_b = env["base_a"], env["base_b"]

    assert client.get(_get(base_a, "LP04ADD000000001", "work/add/Price%20check")).status_code == 200
    task_id = 4  # seed_nordlicht_v05_workspace creates task.1..3

    # A claims at t0 -> generation 1, expires at t0 + 120
    r_claim_a = _run(store, env["cap_a"], "LP04CLMA0000002", "work/claim/4", env["grant_a"])
    assert r_claim_a.http_status == 200 and r_claim_a.code == "BATCH_EXECUTED"
    assert r_claim_a.slots[0].meta["generation"] == "1"
    assert _task_row(store, task_id)["lease_grant_id"] == env["grant_a"].id

    # B claims at A's exact expiry -> generation 2
    clock.advance(120)
    r_claim_b = _run(store, env["cap_b"], "LP04CLMB0000002", "work/claim/4", env["grant_b"])
    assert r_claim_b.http_status == 200 and r_claim_b.code == "BATCH_EXECUTED"
    assert r_claim_b.slots[0].meta["generation"] == "2"
    row = _task_row(store, task_id)
    assert int(row["generation"]) == 2 and int(row["lease_grant_id"]) == env["grant_b"].id

    # A's late finish must be rejected with STALE_LEASE and cause zero state change
    assert client.get(_get(base_a, "LP04NOTEA0000001", "note/add/Late%20result")).status_code == 200
    version_before = store.read_entry_snapshot(env["cap_a"])[1].workspace.version
    r_late = _run(store, env["cap_a"], "LP04FINA0000001", "work/finish/4/1/4", env["grant_a"])
    assert r_late.http_status == 409 and r_late.code == "STALE_LEASE"
    assert store.read_entry_snapshot(env["cap_a"])[1].workspace.version == version_before
    row = _task_row(store, task_id)
    assert int(row["generation"]) == 2 and int(row["lease_grant_id"]) == env["grant_b"].id
    assert row["status"] != "DONE" and row["result_note_id"] is None

    # B can finish exactly once with a visible local result note
    assert client.get(_get(base_b, "LP04NOTEB0000001", "note/add/Final%20result")).status_code == 200
    r_done = _run(store, env["cap_b"], "LP04FINB0000001", "work/finish/4/2/5", env["grant_b"])
    assert r_done.http_status == 200 and r_done.code == "BATCH_EXECUTED"
    row = _task_row(store, task_id)
    assert row["status"] == "DONE" and int(row["result_note_id"]) == 5
    assert row["lease_grant_id"] is None and row["lease_expires_at"] is None
    r_again = _run(store, env["cap_b"], "LP04FINB0000002", "work/finish/4/2/5", env["grant_b"])
    assert r_again.http_status == 409 and r_again.code == "STALE_LEASE"


def test_renew_release_expiry_and_generation(tmp_path: Path):
    env = _make_env(tmp_path)
    store = env["store"]
    clock = env["clock"]
    assert (
        _run(store, env["cap_a"], "LP04ADD000000002", "work/add/Renew%20me", env["grant_a"]).http_status
        == 200
    )

    assert _run(store, env["cap_a"], "LP04CLMA0000003", "work/claim/4", env["grant_a"]).http_status == 200
    clock.advance(60)
    r_renew = _run(store, env["cap_a"], "LP04RENA0000001", "work/renew/4/1", env["grant_a"])
    assert r_renew.http_status == 200 and r_renew.code == "BATCH_EXECUTED"
    assert r_renew.slots[0].meta["generation"] == "1"
    assert _task_row(store, 4)["lease_expires_at"] == clock() + 120

    # Original deadline has passed, but the renewed lease is still active
    clock.advance(60)
    r_conflict = _run(store, env["cap_b"], "LP04CLMB0000003", "work/claim/4", env["grant_b"])
    assert r_conflict.http_status == 409 and r_conflict.code == "CLAIM_CONFLICT"

    r_release = _run(store, env["cap_a"], "LP04RELA0000001", "work/release/4/1", env["grant_a"])
    assert r_release.http_status == 200 and r_release.code == "BATCH_EXECUTED"
    row = _task_row(store, 4)
    assert row["status"] == "OPEN" and int(row["generation"]) == 1 and row["lease_grant_id"] is None

    r_reclaim = _run(store, env["cap_b"], "LP04CLMB0000004", "work/claim/4", env["grant_b"])
    assert r_reclaim.http_status == 200 and r_reclaim.slots[0].meta["generation"] == "2"

    # Expiry alone causes no write
    assert (
        _run(store, env["cap_a"], "LP04ADD000000003", "work/add/Expire%20me", env["grant_a"]).http_status
        == 200
    )
    assert _run(store, env["cap_a"], "LP04CLMA0000004", "work/claim/5", env["grant_a"]).http_status == 200
    version_before = store.read_entry_snapshot(env["cap_a"])[1].workspace.version
    clock.advance(120)
    assert store.read_entry_snapshot(env["cap_a"])[1].workspace.version == version_before
    r_expired = _run(store, env["cap_b"], "LP04CLMB0000005", "work/claim/5", env["grant_b"])
    assert r_expired.http_status == 200 and r_expired.slots[0].meta["generation"] == "2"


def test_managed_task_rejects_ordinary_task_done(tmp_path: Path):
    env = _make_env(tmp_path)
    store = env["store"]
    assert (
        _run(store, env["cap_a"], "LP04ADD000000004", "work/add/Managed", env["grant_a"]).http_status == 200
    )
    assert _run(store, env["cap_a"], "LP04CLMA0000005", "work/claim/4", env["grant_a"]).http_status == 200
    version_before = store.read_entry_snapshot(env["cap_a"])[1].workspace.version
    r = _run(store, env["cap_a"], "LP04DONE00000001", "task/done/4", env["grant_a"])
    assert r.http_status == 409 and r.code == "LEASE_REQUIRED"
    assert store.read_entry_snapshot(env["cap_a"])[1].workspace.version == version_before
    assert _task_row(store, 4)["status"] != "DONE"

    # Ordinary tasks keep Standard Library semantics
    r2 = _run(store, env["cap_a"], "LP04DONE00000002", "task/add/Ordinary/--/task/done/@1", env["grant_a"])
    assert r2.http_status == 200 and r2.code == "BATCH_EXECUTED"
    assert r2.slots[1].code == "TASK_COMPLETED"


def test_help_advertises_lease_seconds(tmp_path: Path):
    env = _make_env(tmp_path)
    r = env["client"].get(env["base_a"])
    assert r.status_code == 200
    assert "lease_seconds=" in r.text
