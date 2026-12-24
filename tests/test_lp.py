"""LP 0.1 Rev.4 F01–F03. Isolated DBs and separately authenticated agent reads."""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from pcp import lp
from pcp.app import create_app
from pcp.cli import main
from pcp.config import Settings
from pcp.handover import mask_path_for_log
from pcp.identifiers import generate_nonce
from pcp.nbl.registry import ALL_BASIC_V05_MODULES, READER_V05_MODULES
from pcp.storage import GrantScope, Storage

READ = READER_V05_MODULES + (lp.DISCOVERY,)
FED = READ + (lp.FEDERATION,)
WRITE = ALL_BASIC_V05_MODULES + (lp.DISCOVERY, lp.FEDERATION)
DEAD_DROP_WRITE = WRITE + (lp.DEAD_DROP,)
MD = {"Accept": "text/markdown"}


def profile(name, **overrides):
    return (
        dict(
            directory="urn:lab:trial",
            workspace=name,
            node=name + "-1",
            epoch=1,
            role="primary",
            services=[{"name": "freight", "description": "Crates", "attributes": {"max_crates": 22}}],
        )
        | overrides
    )


def instance(tmp_path, name):
    cfg = Settings(db_path=tmp_path / (name + ".db"), mount_prefix="/pcp/0.4")
    db = Storage(cfg.db_path)
    ws = db.create_workspace(slug=name, name=name, config={"lp": profile(name)})
    return (
        db,
        ws,
        TestClient(create_app(cfg, storage=db), base_url="https://" + name + ".example", headers=MD),
    )


def grant(db, ws, modules, **kwargs):
    cap, rec = db.create_grant(ws.id, modules=modules, protocol_version="0.5", **kwargs)
    return "/pcp/0.5/" + cap, rec


def test_f01_readonly_and_gates(tmp_path):
    db, ws, c = instance(tmp_path, "blue")
    base, g = grant(db, ws, READ)
    page = c.get(base)
    assert "LP_NODE" in page.text and "LP_DIRECTORY" not in page.text
    for part in ("/lp/node", "/s/" + generate_nonce() + "/lp/node"):
        r = c.get(base + part)
        assert r.status_code == 200 and "DIRECTORY: urn:lab:trial" in r.text and "EPOCH: 1" in r.text
        assert 'SERVICE: {"name":"freight"' in r.text
        for word in (" · WRITE", "NONCES:", "/n/", "core.write", "nbl.batch"):
            assert word not in r.text
    assert c.get(base + "/lp/directory").status_code == 404
    assert c.get(base + "/lp/resolve/blue").status_code == 404
    assert c.get(grant(db, ws, READER_V05_MODULES)[0] + "/lp/node").status_code == 404
    assert c.get(base.replace("0.5", "0.4") + "/lp/node").status_code == 404
    assert c.get(base + "/lp/node", headers={"User-Agent": "Slackbot"}).status_code == 204
    assert c.head(base + "/lp/node").content == b""
    db.revoke_grant(str(g.id))
    assert c.get(base + "/lp/node").status_code == 404
    with pytest.raises(ValueError):
        grant(db, ws, READER_V05_MODULES + (lp.FEDERATION,))
    with pytest.raises(ValueError):
        db.create_grant(ws.id, modules=READ, protocol_version="0.4")


@pytest.fixture
def pair(tmp_path, monkeypatch):
    a, ws, ca = instance(tmp_path, "blue")
    b, other, cb = instance(tmp_path, "green")
    for db, workspace, c in ((a, ws, ca), (b, other, cb)):
        db.set_next_id(workspace.id, "note", 17)
        w, _ = grant(db, workspace, WRITE)
        assert c.get(w + "/n/" + generate_nonce() + "/b/note/add/" + workspace.slug).status_code == 200
    local, _ = grant(a, ws, FED)
    external, export = grant(b, other, READ, scope=GrantScope(allowed_note_ids=frozenset({17})))
    url = "https://green.example" + external
    contact = dict(workspace="green", node="green-1", role="primary", epoch=1, entry=url)
    a.set_workspace_config(ws.id, {"lp": profile("blue", contacts=[contact])})
    calls = []

    def fetch(entry, path):
        calls.append(path)
        assert urlsplit(entry).hostname == "green.example"
        r = cb.get(urlsplit(entry).path + path)
        if r.status_code != 200:
            raise ValueError
        return lp.rows_from_markdown(r.text)

    monkeypatch.setattr(lp, "fetch", fetch)
    yield a, ws, ca, local, b, other, export, contact, calls


def test_f02_qualified_ref_and_bare_local(pair):
    db, ws, c, base, remote, other, export, contact, calls = pair
    for ref in ("note.17", "blue:note.17"):
        r = c.get(base + "/lp/resolve/" + ref)
        assert "REFERENCE: blue:note.17" in r.text and '"text":"blue"' in r.text
    assert not calls
    assert "LP_DIRECTORY" in c.get(base).text
    page = c.get(base + "/s/" + generate_nonce() + "/lp/directory")
    assert page.status_code == 200 and "WORKSPACE: green" in page.text and "WORKSPACE: blue" in page.text
    assert contact["entry"].split("/")[-1] not in page.text
    assert c.get(base + "/lp/resolve/green").status_code == 200
    r = c.get(base + "/lp/resolve/green:note.17")
    assert "REFERENCE: green:note.17" in r.text and '"text":"green"' in r.text
    assert "TYPE: note | ID: 17 | REVISION: 1" in r.text
    assert c.get(base + "/lp/resolve/green:note.18").status_code == 404
    assert c.get(base + "/lp/resolve/unknown:note.17").status_code == 404
    assert "UNRESOLVED" in c.get(base + "/lp/resolve/unknown").text
    assert c.get(base + "/lp/record/green:note.17").status_code == 404
    assert c.get(base + "/lp/resolve/green:note.9999999999999999999").status_code == 404
    assert contact["entry"].split("/")[-1] not in r.text
    r = c.get(base + "/lp/directory", headers={"User-Agent": "Google", "Accept": "text/html"})
    assert "WORKSPACE: green" in r.text and "href=" not in r.text
    remote.revoke_grant(str(export.id))
    r = c.get(base + "/lp/directory", headers={"User-Agent": "Google", "Accept": "text/html"})
    assert "UNRESOLVED" in r.text and "PARTIAL" in r.text
    assert c.get(base + "/lp/resolve/green:note.17").status_code == 404
    assert db.get_workspace_version(ws.id) == remote.get_workspace_version(other.id) == 1


def test_f02_qualified_ref_task_and_dd_cross_workspace(pair, tmp_path):
    """Same as test_f02_qualified_ref_and_bare_local, for tasks and board posts (LP-02)."""
    db, ws, c, base, remote, other, _, _, calls = pair
    cfg = Settings(db_path=tmp_path / "green-client.db", mount_prefix="/pcp/0.4")
    cb = TestClient(create_app(cfg, storage=remote), base_url="https://green.example", headers=MD)

    w_blue, _ = grant(db, ws, WRITE)
    w_green, _ = grant(remote, other, WRITE)
    assert c.get(w_blue + "/n/" + generate_nonce() + "/b/task/add/blue-task").status_code == 200
    assert c.get(w_blue + "/n/" + generate_nonce() + "/b/dd/post/blue-post").status_code == 200
    assert cb.get(w_green + "/n/" + generate_nonce() + "/b/task/add/green-task").status_code == 200
    assert cb.get(w_green + "/n/" + generate_nonce() + "/b/dd/post/green-post").status_code == 200

    # Complete the task and claim the board post on green only.
    assert cb.get(w_green + "/n/" + generate_nonce() + "/b/task/done/1").status_code == 200
    assert cb.get(w_green + "/n/" + generate_nonce() + "/b/dd/claim/1").status_code == 200

    blue_version = db.get_workspace_version(ws.id)
    green_version = remote.get_workspace_version(other.id)

    for kind, text in (("task", "blue-task"), ("dd", "blue-post")):
        for ref in (f"{kind}.1", f"blue:{kind}.1"):
            r = c.get(base + "/lp/resolve/" + ref)
            assert f"REFERENCE: blue:{kind}.1" in r.text and f'"text":"{text}"' in r.text
            assert f"TYPE: {kind} | ID: 1 | REVISION: 1" in r.text
    assert not calls

    r = c.get(base + "/lp/resolve/green:task.1")
    assert "REFERENCE: green:task.1" in r.text
    assert '"text":"green-task"' in r.text and '"status":"DONE"' in r.text
    assert "TYPE: task | ID: 1 | REVISION: 2" in r.text

    r = c.get(base + "/lp/resolve/green:dd.1")
    assert "REFERENCE: green:dd.1" in r.text
    assert '"text":"green-post"' in r.text and '"status":"CLAIMED"' in r.text
    assert "TYPE: dd | ID: 1 | REVISION: 2" in r.text

    assert db.get_workspace_version(ws.id) == blue_version
    assert remote.get_workspace_version(other.id) == green_version


def test_f03_conflict_no_remote_request_and_no_local_write(pair):
    db, ws, c, base, _, _, _, contact, calls = pair
    duplicate = contact | {"node": "green-alt"}
    db.set_workspace_config(ws.id, {"lp": profile("blue", contacts=[contact, duplicate])})
    for suffix in ("/lp/resolve/green:note.17", "/lp/directory"):
        r = c.get(base + suffix)
        assert r.status_code == 409 and "AUTHORITY_CONFLICT" in r.text
    assert not calls
    rival = contact | {"workspace": "blue"}
    db.set_workspace_config(ws.id, {"lp": profile("blue", contacts=[rival])})
    w, _ = grant(db, ws, WRITE)
    res = c.get(w + "/n/" + generate_nonce() + "/b/note/add/never")
    assert res.status_code == 409 and "AUTHORITY_CONFLICT" in res.text
    assert db.get_workspace_version(ws.id) == 1


@pytest.mark.parametrize(
    "change", [{"directory": "urn:other"}, {"node": "moved"}, {"epoch": 2}, {"role": "replica"}]
)
def test_mismatched_destination_is_unresolved(pair, change):
    _, _, c, base, b, ws, _, _, _ = pair
    b.set_workspace_config(ws.id, {"lp": profile("green", **change)})
    assert "UNRESOLVED" in c.get(base + "/lp/resolve/green:note.17").text


def test_no_stale_fallback_or_redirect(pair):
    db, ws, c, base, _, _, _, contact, calls = pair
    db.set_workspace_config(
        ws.id, {"lp": profile("blue", contacts=[contact, contact | {"epoch": 2, "entry": None}])}
    )
    assert "UNRESOLVED" in c.get(base + "/lp/resolve/green").text
    assert not calls
    assert "note.17" not in mask_path_for_log(base + "/lp/resolve/green:note.17")
    for suffix in ("?test=1", "/help", "#x"):
        with pytest.raises(ValueError):
            lp.endpoint(contact["entry"] + suffix)


def test_cli_profile_and_opt_in(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PCP_DB_PATH", str(tmp_path / "local.db"))
    assert main(["workspace", "create", "--slug", "blue", "--name", "Blue"]) == 0
    args = ["grant", "create", "--workspace", "blue", "--lp", "federation", "--profile", "read"]
    assert main(args) == 1
    f = tmp_path / "node.json"
    f.write_text(json.dumps(profile("blue")))
    assert main(["lp", "configure", "--workspace", "blue", "--file", str(f)]) == 0
    assert main(args) == 0
    assert "lp.discovery lp.federation" in capsys.readouterr().out


def test_regular_grants_remain_local_and_private(pair):
    db, ws, c, base, remote, other, _, contact, calls = pair
    path, _ = grant(db, ws, ALL_BASIC_V05_MODULES)
    assert c.get(path + "/lp/node").status_code == 404
    assert "LP_RECORD" not in c.get(path).text
    assert "NOTE_CREATED" in c.get(path + "/n/" + generate_nonce() + "/b/note/add/local").text
    assert not calls
    assert "note.18" in c.get(path + "/read/note/18").text
    write_peer, _ = grant(remote, other, WRITE)
    member = contact | {"entry": "https://green.example" + write_peer}
    db.set_workspace_config(ws.id, {"lp": profile("blue", contacts=[member])})
    assert "UNRESOLVED" in c.get(base + "/lp/resolve/green").text


def test_revisions_and_scoped_record_read(tmp_path):
    db, ws, c = instance(tmp_path, "blue")
    w, _ = grant(db, ws, WRITE)
    limited, _ = grant(db, ws, READ, scope=GrantScope(allowed_task_ids=frozenset()))

    def run(program):
        assert c.get(w + "/n/" + generate_nonce() + "/b/" + program).status_code == 200

    run("task/add/Review/--/dd/post/Check")
    assert c.get(limited + "/lp/record/task.1").status_code == 404
    for target in ("task.1", "dd.1"):
        assert "REVISION: 1" in c.get(w + "/lp/record/" + target).text
    run("task/done/1/--/dd/claim/1")
    for target in ("task.1", "dd.1"):
        assert "REVISION: 2" in c.get(w + "/lp/record/" + target).text


def test_provider_rechecks_capacity_after_quote(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    from pcp.applications.loader import load_package
    from pcp.applications.runtime import Refused

    lab = Path(__file__).resolve().parents[1] / "experiments" / "discovery"
    monkeypatch.setenv("FREIGHT_BRIEF", str(lab / "profiles" / "jetty.json"))
    handler = load_package(lab / "freight").handlers["freight/book"].function
    outgoing = {"events": [{"kind": "quote", "order": "trial", "to": "orchard"}]}
    data = {"events": outgoing["events"], "remaining": {"swift": 40, "gull": None, "breeze": 18, "lark": 36}}
    incoming = [
        {"kind": "request", "destination": "Pier 9", "crates": 28, "deadline": "15:00"},
        {"kind": "accept", "service": "gull", "crates": 28, "arrival": "14:35", "eur": 493},
    ]
    for item in incoming:
        item.update({"order": "trial", "from": "orchard", "to": "jetty"})
    directory = SimpleNamespace(
        export=lambda name: (SimpleNamespace(state=2, epoch=1), {"workspace": name, "events": incoming})
    )
    context = SimpleNamespace(federation=directory, get=data.get, set=data.__setitem__)
    for left, error in [(None, "CAPACITY_UNKNOWN"), (27, "INSUFFICIENT_CAPACITY")]:
        data["remaining"]["gull"] = left
        with pytest.raises(Refused, match=error):
            handler("trial", context)
        assert len(data["events"]) == 1
        assert data["remaining"]["gull"] == left
    data["remaining"]["gull"] = 30
    result = handler("trial", context)
    assert result["published"]["booking"].startswith("bk_")
    assert data["remaining"]["gull"] == 2


def test_f04_f05_dead_drop_delivery_and_idempotency(tmp_path, monkeypatch):
    """LP-03 Rev. 4 §27.2 (F04 & F05): opt-in cross-workspace dead-drop delivery."""
    src_db, src_ws, _ = instance(tmp_path, "blue")
    dst_db, dst_ws, dst_client = instance(tmp_path, "green")

    # Configure green's directory so blue is a member (no remote fetch should ever occur).
    blue_contact = dict(workspace="blue", node="blue-1", role="primary", epoch=1)
    dst_db.set_workspace_config(dst_ws.id, {"lp": profile("green", contacts=[blue_contact])})

    def fail_if_fetched(entry, path):
        raise AssertionError("drop/deliver must never fetch the source workspace")

    monkeypatch.setattr(lp, "fetch", fail_if_fetched)

    # Opt-in gating: regular grant without lp.dead_drop cannot use drop/deliver.
    no_opt_in, _ = grant(dst_db, dst_ws, WRITE)
    r = dst_client.get(
        no_opt_in + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.19/1/Check%20the%20quote"
    )
    assert r.status_code == 422 and "UNKNOWN_OP" in r.text

    # Read-only grant with lp.dead_drop cannot write (batch route unavailable without nbl.batch,
    # and drop/deliver is disabled without core.write even when nbl.batch is present).
    ro_dd, _ = grant(dst_db, dst_ws, FED + ("std.board", lp.DEAD_DROP))
    r = dst_client.get(ro_dd + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.19/1/Check%20the%20quote")
    assert r.status_code == 404
    rb_dd, _ = grant(dst_db, dst_ws, FED + ("nbl.batch", "std.board", lp.DEAD_DROP))
    r = dst_client.get(rb_dd + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.19/1/Check%20the%20quote")
    assert r.status_code == 422 and "UNKNOWN_OP" in r.text

    # lp.dead_drop requires PCP 0.5 and lp.discovery.
    with pytest.raises(ValueError):
        grant(dst_db, dst_ws, ALL_BASIC_V05_MODULES + (lp.FEDERATION, lp.DEAD_DROP))
    with pytest.raises(ValueError):
        dst_db.create_grant(dst_ws.id, modules=DEAD_DROP_WRITE, protocol_version="0.4")

    # Destination grant with opt-in lp.dead_drop.
    dst_write, _ = grant(dst_db, dst_ws, DEAD_DROP_WRITE)

    # Directory membership gate: workspace outside configured directory is rejected with UNRESOLVED.
    r = dst_client.get(dst_write + "/n/" + generate_nonce() + "/b/drop/deliver/rogue:dd.19/1/Nope")
    assert r.status_code == 404 and "UNRESOLVED" in r.text
    assert dst_db.get_workspace_version(dst_ws.id) == 0

    # F04: First delivery stores copy + immutable origin and advances version once.
    n1 = generate_nonce()
    prog = "/b/drop/deliver/blue:dd.19/1/Check%20the%20quote"
    r1 = dst_client.get(dst_write + "/n/" + n1 + prog)
    assert r1.status_code == 200
    assert "RESULT: OK | CODE: BATCH_EXECUTED" in r1.text and "EXECUTED_STATE: v1" in r1.text
    assert "@1 OK | drop/deliver | dd.1 | DELIVERED" in r1.text
    assert dst_db.get_workspace_version(dst_ws.id) == 1
    assert src_db.get_workspace_version(src_ws.id) == 0

    # Verify stored BoardRecord carries immutable origin metadata and renders cleanly.
    read_res = dst_client.get(dst_write + "/read/dd/1")
    assert read_res.status_code == 200
    assert "Check the quote" in read_res.text
    assert "origin=blue:dd.19@1" in read_res.text

    # Same-nonce retry returns the original receipt (ALREADY_APPLIED) with original DELIVERED result.
    r1_replay = dst_client.get(dst_write + "/n/" + n1 + prog)
    assert r1_replay.status_code == 200
    assert "ALREADY_APPLIED" in r1_replay.text
    assert "@1 OK | drop/deliver | dd.1 | DELIVERED" in r1_replay.text
    assert dst_db.get_workspace_version(dst_ws.id) == 1

    # F04: Retry with a NEW nonce and the same text returns UNCHANGED and original local ID, no version bump.
    n2 = generate_nonce()
    r2 = dst_client.get(dst_write + "/n/" + n2 + prog)
    assert r2.status_code == 200
    assert "RESULT: OK | CODE: BATCH_EXECUTED" in r2.text and "EXECUTED_STATE: v1" in r2.text
    assert "@1 OK | drop/deliver | dd.1 | UNCHANGED" in r2.text
    assert dst_db.get_workspace_version(dst_ws.id) == 1
    assert "REVISION: 1" in dst_client.get(dst_write + "/lp/record/dd.1").text

    # F05: Different text under the same delivery key returns DELIVERY_CONFLICT and preserves original post.
    n3 = generate_nonce()
    r3 = dst_client.get(dst_write + "/n/" + n3 + "/b/drop/deliver/blue:dd.19/1/Altered%20quote")
    assert r3.status_code == 409
    assert "DELIVERY_CONFLICT" in r3.text
    assert dst_db.get_workspace_version(dst_ws.id) == 1
    assert "Check the quote" in dst_client.get(dst_write + "/read/dd/1").text
    assert "Altered quote" not in dst_client.get(dst_write + "/read/dd/1").text
    assert "REVISION: 1" in dst_client.get(dst_write + "/lp/record/dd.1").text

    # Different source revision is a distinct delivery -> new local dd ID and version bump.
    r4 = dst_client.get(dst_write + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.19/2/Updated%20quote")
    assert r4.status_code == 200
    assert "@1 OK | drop/deliver | dd.2 | DELIVERED" in r4.text
    assert dst_db.get_workspace_version(dst_ws.id) == 2

    # Atomic rollback: a later slot failure rolls back the delivery so a subsequent retry succeeds.
    r_rb = dst_client.get(
        dst_write + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.20/1/RollbackMe/--/note/read/9999"
    )
    assert r_rb.status_code == 404
    assert dst_db.get_workspace_version(dst_ws.id) == 2
    r_after = dst_client.get(dst_write + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.20/1/RollbackMe")
    assert r_after.status_code == 200
    assert "@1 OK | drop/deliver | dd.3 | DELIVERED" in r_after.text
    assert dst_db.get_workspace_version(dst_ws.id) == 3

    # Ordinary dd/post behavior remains unchanged (no origin metadata).
    r_post = dst_client.get(dst_write + "/n/" + generate_nonce() + "/b/dd/post/Ordinary%20post")
    assert r_post.status_code == 200
    assert "@1 OK | dd/post | dd.4 | DD_POSTED" in r_post.text
    post_view = dst_client.get(dst_write + "/read/dd/4").text
    assert "Ordinary post" in post_view and "origin=" not in post_view


def test_lp03_database_upgrade_from_pre_origin_schema(tmp_path):
    """Pre-LP-03 databases without origin_* columns upgrade cleanly and reopen twice."""
    import sqlite3

    db_path = tmp_path / "legacy_059.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE workspaces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            project TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL DEFAULT 0,
            config_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE TABLE board_posts (
            workspace_id INTEGER NOT NULL,
            id INTEGER NOT NULL,
            content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'OPEN',
            parent_id INTEGER,
            ref_type TEXT,
            ref_id INTEGER,
            claimed_by_grant_id INTEGER,
            claimed_at TEXT,
            deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            PRIMARY KEY (workspace_id, id)
        );
        INSERT INTO workspaces (id, slug, name, version, config_json, created_at)
        VALUES (1, 'green', 'Green', 1, '{}', '2026-12-01T00:00:00Z');
        INSERT INTO board_posts (workspace_id, id, content, status, deleted, created_at)
        VALUES (1, 1, 'Legacy post survives upgrade', 'OPEN', 0, '2026-12-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    # First startup migrates board_posts columns and creates the unique delivery index.
    store1 = Storage(db_path)
    with sqlite3.connect(str(db_path)) as check:
        idx = check.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='board_post_delivery_key'"
        ).fetchone()
        assert idx is not None
        row = check.execute("SELECT content FROM board_posts WHERE workspace_id=1 AND id=1").fetchone()
        assert row == ("Legacy post survives upgrade",)

    # Second startup succeeds cleanly with the preserved post intact.
    store2 = Storage(db_path)
    ws = store2.get_workspace_by_slug("green")
    assert ws is not None
    cap, _ = store2.create_grant(ws.id, modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")
    found = store2.read_object(cap, "dd", 1, protocol_version="0.5")
    assert found is not None and found[2] is not None
    assert found[2].content == "Legacy post survives upgrade"
    assert found[2].origin_directory is None
    assert store1.get_workspace_version(ws.id) == 1


def test_lp03_scoped_board_access_hides_existing_delivery(tmp_path):
    """A restricted grant cannot discover or distinguish a hidden delivered post."""
    dst_db, dst_ws, dst_client = instance(tmp_path, "green")
    blue_contact = dict(workspace="blue", node="blue-1", role="primary", epoch=1)
    dst_db.set_workspace_config(dst_ws.id, {"lp": profile("green", contacts=[blue_contact])})

    full_write, _ = grant(dst_db, dst_ws, DEAD_DROP_WRITE)
    r1 = dst_client.get(full_write + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.19/1/Secret%20quote")
    assert r1.status_code == 200 and "@1 OK | drop/deliver | dd.1 | DELIVERED" in r1.text
    assert dst_db.get_workspace_version(dst_ws.id) == 1

    # Restricted grant cannot see dd.1.
    scoped_write, _ = grant(
        dst_db, dst_ws, DEAD_DROP_WRITE, scope=GrantScope(allowed_dd_ids=frozenset({999}))
    )
    assert dst_client.get(scoped_write + "/read/dd/1").status_code == 404

    # Both matching and conflicting text yield identical non-disclosing 404 NOT_FOUND responses.
    for payload in ("Secret%20quote", "Different%20quote"):
        res = dst_client.get(
            scoped_write + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.19/1/" + payload
        )
        assert res.status_code == 404
        assert "NOT_FOUND" in res.text
        assert "dd.1" not in res.text
        assert "Secret quote" not in res.text
        assert "UNCHANGED" not in res.text
        assert "DELIVERY_CONFLICT" not in res.text

    assert dst_db.get_workspace_version(dst_ws.id) == 1
    assert "Secret quote" in dst_client.get(full_write + "/read/dd/1").text


def test_lp03_module_dependencies_enforced(tmp_path):
    """Rev. 4 §25: lp.dead_drop requires lp.discovery, lp.federation, std.board and core.read."""
    db, ws, client = instance(tmp_path, "green")
    blue_contact = dict(workspace="blue", node="blue-1", role="primary", epoch=1)
    db.set_workspace_config(ws.id, {"lp": profile("green", contacts=[blue_contact])})

    # Missing lp.discovery
    with pytest.raises(ValueError):
        grant(db, ws, ALL_BASIC_V05_MODULES + (lp.FEDERATION, lp.DEAD_DROP))
    # Missing lp.federation
    with pytest.raises(ValueError):
        grant(db, ws, ALL_BASIC_V05_MODULES + (lp.DISCOVERY, lp.DEAD_DROP))
    # Missing std.board (has std.note only)
    with pytest.raises(ValueError):
        grant(
            db,
            ws,
            (
                "core.read",
                "core.write",
                "core.next",
                "nbl.batch",
                "std.note",
                lp.DISCOVERY,
                lp.FEDERATION,
                lp.DEAD_DROP,
            ),
        )
    # Missing std.board (no std.* modules at all)
    with pytest.raises(ValueError):
        grant(
            db,
            ws,
            ("core.read", "core.write", "core.next", "nbl.batch", lp.DISCOVERY, lp.FEDERATION, lp.DEAD_DROP),
        )

    # Even if a legacy/tampered DB row lacks lp.federation or std.board, drop/deliver is not advertised or runnable.
    cap, rec = grant(db, ws, DEAD_DROP_WRITE)
    import sqlite3

    for incomplete in (
        ("core.read", "core.write", "core.next", "nbl.batch", "std.board", lp.DISCOVERY, lp.DEAD_DROP),
        ("core.read", "core.write", "core.next", "nbl.batch", lp.DISCOVERY, lp.FEDERATION, lp.DEAD_DROP),
    ):
        with sqlite3.connect(str(db.db_path)) as conn:
            conn.execute(
                "UPDATE grants SET modules_json=? WHERE id=?", (json.dumps(list(incomplete)), rec.id)
            )
            conn.commit()
        assert "drop/deliver" not in client.get(cap + "/help").text
        res = client.get(cap + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.19/1/Blocked")
        assert res.status_code == 422 and "UNKNOWN_OP" in res.text


def test_lp03_cli_grant_help_and_delivery(tmp_path, monkeypatch, capsys):
    """pcp grant create --lp dead_drop enables drop/deliver while keeping --lp federation unchanged."""
    db_path = tmp_path / "cli_lp03.db"
    monkeypatch.setenv("PCP_DB_PATH", str(db_path))
    assert main(["workspace", "create", "--slug", "green", "--name", "Green"]) == 0
    blue_contact = dict(workspace="blue", node="blue-1", role="primary", epoch=1)
    prof_file = tmp_path / "green.json"
    prof_file.write_text(json.dumps(profile("green", contacts=[blue_contact])), encoding="utf-8")
    assert main(["lp", "configure", "--workspace", "green", "--file", str(prof_file)]) == 0
    capsys.readouterr()

    # Existing --lp federation grant retains its permissions (no lp.dead_drop).
    assert main(["grant", "create", "--workspace", "green", "--profile", "rw", "--lp", "federation"]) == 0
    fed_out = capsys.readouterr().out
    assert "lp.dead_drop" not in fed_out
    fed_url = next(line.split("Entry URL: ", 1)[1] for line in fed_out.splitlines() if "Entry URL: " in line)
    fed_path = urlsplit(fed_url).path

    # Explicit --lp dead_drop grant enables drop/deliver.
    assert main(["grant", "create", "--workspace", "green", "--profile", "rw", "--lp", "dead_drop"]) == 0
    dd_out = capsys.readouterr().out
    assert "lp.dead_drop" in dd_out and "lp.federation" in dd_out
    dd_url = next(line.split("Entry URL: ", 1)[1] for line in dd_out.splitlines() if "Entry URL: " in line)
    dd_path = urlsplit(dd_url).path

    cfg = Settings(db_path=db_path)
    db = Storage(db_path)
    with TestClient(create_app(cfg, storage=db), base_url="https://green.example", headers=MD) as c:
        fed_help = c.get(fed_path + "/help")
        assert fed_help.status_code == 200 and "drop/deliver" not in fed_help.text
        dd_help = c.get(dd_path + "/help")
        assert dd_help.status_code == 200 and "drop/deliver" in dd_help.text
        res = c.get(dd_path + "/n/" + generate_nonce() + "/b/drop/deliver/blue:dd.19/1/From%20CLI")
        assert res.status_code == 200 and "@1 OK | drop/deliver | dd.1 | DELIVERED" in res.text


def test_lp03_history_projects_delivered_and_unchanged_and_respects_scope(tmp_path):
    """core.history projects DELIVERED and UNCHANGED deliveries and omits hidden targets."""
    dst_db, dst_ws, dst_client = instance(tmp_path, "green")
    blue_contact = dict(workspace="blue", node="blue-1", role="primary", epoch=1)
    dst_db.set_workspace_config(dst_ws.id, {"lp": profile("green", contacts=[blue_contact])})

    hist_write, _ = grant(dst_db, dst_ws, DEAD_DROP_WRITE + ("core.history",))
    restricted_hist, _ = grant(
        dst_db,
        dst_ws,
        READER_V05_MODULES + ("core.history",),
        scope=GrantScope(allowed_dd_ids=frozenset({999})),
    )

    prog = "/b/drop/deliver/blue:dd.19/1/History%20check"
    r1 = dst_client.get(hist_write + "/n/" + generate_nonce() + prog)
    assert r1.status_code == 200 and "@1 OK | drop/deliver | dd.1 | DELIVERED" in r1.text
    r2 = dst_client.get(hist_write + "/n/" + generate_nonce() + prog)
    assert r2.status_code == 200 and "@1 OK | drop/deliver | dd.1 | UNCHANGED" in r2.text

    full_hist = dst_client.get(hist_write + "/history")
    assert full_hist.status_code == 200
    assert "DELIVERED dd.1" in full_hist.text
    assert "UNCHANGED dd.1" in full_hist.text

    scoped_hist = dst_client.get(restricted_hist + "/history")
    assert scoped_hist.status_code == 200
    assert "dd.1" not in scoped_hist.text
    assert "DELIVERED" not in scoped_hist.text
    assert "UNCHANGED" not in scoped_hist.text


def test_local_service_jobs_commit_replay_and_never_redispatch_unknown(tmp_path):
    from pcp.jobs import OutcomeUnknown, run_one

    db, ws, client = instance(tmp_path, "blue")
    service = {
        "name": "freight",
        "description": "Check a quote",
        "version": "1",
        "output_schema": {"type": "boolean"},
    }
    db.set_workspace_config(ws.id, {"lp": profile("blue", services=[service])})
    base, _ = grant(db, ws, WRITE + (lp.JOBS,))
    other, _ = grant(db, ws, WRITE + (lp.JOBS,))
    view = base + "/lp/job/"
    assert '"version":"1"' in client.get(base + "/lp/services").text
    assert client.get(base + "/n/" + generate_nonce() + "/b/note/add/quote").status_code == 200

    calls = []

    def worker(job):
        calls.append(job)
        if job.id == 3:
            raise OutcomeUnknown()
        return job.id == 1

    handlers = {("freight", "1"): worker}
    submit = base + "/n/" + generate_nonce() + "/b/job/submit/freight/1"
    rolled_back = client.get(submit + "/--/note/read/99")
    assert rolled_back.status_code == 404
    assert "ACCEPTED" not in rolled_back.text or "ROLLED_BACK" in rolled_back.text
    assert client.get(view + "1").status_code == 404
    assert run_one(db, ws.id, handlers) is None
    assert calls == []

    for job_id, status in enumerate(("SUCCEEDED", "FAILED", "UNKNOWN"), start=1):
        submit = base + "/n/" + generate_nonce() + "/b/job/submit/freight/1"
        accepted = client.get(submit)
        assert accepted.status_code == 200 and f"job.{job_id} | ACCEPTED" in accepted.text
        replay = client.get(submit)
        assert f"job.{job_id} | ACCEPTED" in replay.text and "ALREADY_APPLIED" in replay.text
        assert "STATUS: ACCEPTED" in client.get(view + str(job_id)).text
        assert client.get(other + "/lp/job/" + str(job_id)).status_code == 404
        assert run_one(db, ws.id, handlers) == job_id
        current = client.get(view + str(job_id)).text
        assert "STATUS: " + status in current and "INPUT: note.1 | REVISION: 1" in current
        assert run_one(db, ws.id, handlers) is None
    assert [(job.id, job.version, job.text) for job in calls] == [
        (1, "1", "quote"),
        (2, "1", "quote"),
        (3, "1", "quote"),
    ]


def test_services_dependencies_and_legacy_grant(tmp_path):
    db, ws, client = instance(tmp_path, "blue")
    assert lp.JOBS == lp.SERVICES == "lp.services"
    with pytest.raises(ValueError, match="std.note"):
        grant(db, ws, READ + (lp.SERVICES,))
    with pytest.raises(ValueError, match="lp.discovery"):
        grant(db, ws, ALL_BASIC_V05_MODULES + (lp.SERVICES,))
    with pytest.raises(ValueError, match="0.5"):
        db.create_grant(ws.id, modules=WRITE + (lp.SERVICES,), protocol_version="0.4")
    plain, _ = grant(db, ws, WRITE)
    assert client.get(plain + "/lp/services").status_code == 404
    assert "job/submit" not in client.get(plain + "/help").text
    base, g = grant(db, ws, WRITE + (lp.SERVICES,))
    with db._connect() as con:
        con.execute("UPDATE grants SET modules_json=? WHERE id=?", (json.dumps([*WRITE, "lp.jobs"]), g.id))
    assert "lp.services" in client.get(base + "/lp/node").text
    assert client.get(base + "/lp/services").status_code == 200
    assert "job/submit" in client.get(base + "/help").text


def test_service_names_are_unambiguous_keys():
    service = {"name": "quote", "version": "1", "description": "Example"}
    for rows in ([service, dict(service, version="2")], [dict(service, name="invalid-key")]):
        with pytest.raises(ValueError, match="distinct NBL keys"):
            lp.validate_profile("blue", profile("blue", services=rows))
    lp.validate_profile(
        "blue", profile("blue", services=[{"name": "read-only", "description": "Discovery only"}])
    )


def test_cli_services_from_profile_to_job(tmp_path, monkeypatch, capsys):
    db = tmp_path / "local.db"
    monkeypatch.setenv("PCP_DB_PATH", str(db))
    assert main(["workspace", "create", "--slug", "blue", "--name", "Blue"]) == 0
    config = tmp_path / "service.json"
    config.write_text(
        json.dumps(
            profile(
                "blue",
                services=[
                    {
                        "name": "check",
                        "version": "1",
                        "description": "Example",
                        "output_schema": {"type": "boolean"},
                    }
                ],
            )
        )
    )
    assert main(["lp", "configure", "--workspace", "blue", "--file", str(config)]) == 0
    args = ["grant", "create", "--workspace", "blue", "--lp", "services"]
    assert main(args + ["--pcp-version", "0.4"]) == 1
    capsys.readouterr()

    def entry(profile):
        assert main(args + ["--profile", profile]) == 0
        out = capsys.readouterr().out
        assert "lp.services" in out and "lp.federation" not in out
        return urlsplit(out.split("Entry URL:")[-1].strip()).path

    read = entry("read")
    write = entry("rw")
    with TestClient(create_app(Settings.from_env()), headers=MD) as c:
        assert "/lp/services" in c.get(read).text
        assert "job/submit" not in c.get(read + "/help").text
        assert "INPUT: ID.note" in c.get(read + "/lp/services").text
        assert "job/submit" in c.get(write + "/help").text
        assert c.get(read + "/n/" + generate_nonce() + "/b/job/submit/check/1").status_code == 404
        assert c.get(write + "/n/" + generate_nonce() + "/b/note/add/Test").status_code == 200
        nonce = generate_nonce()
        submitted = c.get(write + "/n/" + nonce + "/b/job/submit/check/1")
        assert "job.1 | ACCEPTED" in submitted.text and "/lp/job/1" in submitted.text
        assert "/lp/job/1" in c.get(write + "/receipt/" + nonce).text
        assert "STATUS: ACCEPTED" in c.get(write + "/lp/job/1").text
        assert c.get(read + "/lp/job/1").status_code == 404
