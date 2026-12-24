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
