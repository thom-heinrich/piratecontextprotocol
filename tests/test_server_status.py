"""Operational measurements must be separate from business state and owner polling."""

import time
from dataclasses import replace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.cockpit import make_cockpit
from pcp.cockpit.status import check_https
from pcp.config import Settings
from pcp.identifiers import hash_cap
from pcp.metrics import Traffic, aggregate, read_report, report_path
from pcp.nbl.registry import ALL_BASIC_V05_MODULES
from pcp.storage import Storage


@pytest.fixture
def env(tmp_path, clock):
    cfg = Settings(
        db_path=tmp_path / "test.db", mount_prefix="/pcp/0.4", public_base_origin="https://node.example"
    )
    store = Storage(cfg.db_path, clock=clock)
    with TestClient(make_cockpit(cfg, store)) as c:
        yield cfg, store, c


def test_node_counts_and_privacy(env, clock):
    cfg, s, c = env
    assert c.get("/_cockpit/status").json()["database"]["workspaces"] == 0
    w1 = s.create_workspace(slug="a", name="A")
    w2 = s.create_workspace(slug="b", name="B")
    cap, _ = s.create_grant(w1.id, modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")
    s.create_grant(w2.id, ttl_seconds=60)
    _, old = s.create_grant(w2.id)
    s.revoke_grant(str(old.id))
    for url in ("/", "/_cockpit/state", "/healthz", "/pcp/0.5/healthz", "/_assets/index.html", "/robots.txt"):
        assert c.get(url).status_code == 200
    start = c.get("/_cockpit/status").json()
    assert start["status"] == "online" and start["source"] == "embedded"
    assert start["database"]["workspaces"] == 2
    assert start["database"]["grants"] == 2 and start["database"]["bytes"] > 0
    assert start["traffic"]["day"]["requests"] == 0
    assert start["probe"]["status"] == "unchecked"
    path = f"/pcp/0.5/{cap}"
    c.get(path, headers={"user-agent": "Google"})
    c.get(path + "/read/note/5")
    c.get(path + "/n/" + "B" * 16 + "/b/note/add/HiddenMarker")
    clock.advance(61)
    resp = c.get("/_cockpit/status")
    assert cap not in resp.text and "HiddenMarker" not in resp.text
    r = resp.json()
    assert r["uptime"] == 61 and r["database"]["grants"] == 1 and r["database"]["receipts"] == 1
    assert r["traffic"]["hour"]["errors"] == 1
    assert r["traffic"]["day"]["readers"] == 1
    assert r["traffic"]["day"]["requests"] == sum(r["traffic"]["day"]["buckets"]) == 3
    clock.advance(3600)
    later = c.get("/_cockpit/status").json()
    assert later["traffic"]["hour"]["requests"] == 0
    assert later["traffic"]["day"]["requests"] == 3
    clock.advance(86400)
    assert c.get("/_cockpit/status").json()["traffic"]["day"]["requests"] == 0
    assert s.get_workspace_version(w1.id) == 1
    assert not report_path(cfg.db_path).exists()


def test_standalone_reports_and_shutdown(tmp_path, monkeypatch):
    monkeypatch.setattr("pcp.metrics.INTERVAL", 0.05)
    cfg = Settings(db_path=tmp_path / "node.db")
    store = Storage(cfg.db_path)
    app = create_app(cfg, storage=store)
    app.publish_metrics = True
    report = report_path(cfg.db_path)
    with TestClient(make_cockpit(cfg, store)) as owner:
        with TestClient(app) as agent:
            assert agent.get("/_cockpit/status").status_code == 404
            assert agent.get("/healthz").status_code == 200
            assert agent.get("/0.5").status_code == 200
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                published = read_report(report)
                if published and sum(v[0] for v in published["minutes"].values()) == 2:
                    break
                time.sleep(0.01)
            status = owner.get("/_cockpit/status").json()
            assert status["source"] == "service" and status["status"] == "online"
            assert status["traffic"]["day"]["requests"] == 2
            owner.get("/0.5")
            assert owner.get("/_cockpit/status").json()["traffic"]["day"]["requests"] == 2
        assert read_report(report)["running"] is False
        assert owner.get("/_cockpit/status").json()["status"] == "offline"
        restarted = create_app(cfg, storage=store)
        restarted.publish_metrics = True
        with TestClient(restarted) as client:
            client.get("/0.4")
        assert owner.get("/_cockpit/status").json()["traffic"]["day"]["requests"] == 3


def test_heartbeat_timeout_and_degraded_database(env, clock):
    cfg, store, c = env
    meter = Traffic(clock)
    meter.record(200, False)
    with patch("pcp.cockpit.status.read_report", return_value=meter.snapshot()):
        clock.advance(16)
        status = c.get("/_cockpit/status").json()
        assert status["status"] == "offline" and status["uptime"] is None
    with patch("pcp.cockpit.status._database", return_value={"ok": False}):
        assert c.get("/_cockpit/status").json()["status"] == "degraded"
    report = report_path(cfg.db_path)
    report.write_text("invalid json")
    assert read_report(report) is None
    assert aggregate(meter.snapshot(), clock())["day"]["requests"] == 1


def test_public_check_is_manual_and_fixed(env):
    cfg, _, c = env
    with patch("pcp.cockpit.status.http.client.HTTPSConnection") as connector:
        assert c.get("/_cockpit/status").json()["publicHealth"] == "https://node.example/pcp/0.5/healthz"
        connector.assert_not_called()
        reply = connector.return_value.getresponse.return_value
        reply.status = 200
        reply.read.return_value = b'{"status":"ok","pcp":"0.5"}'
        assert c.get("/_cockpit/check", params={"url": "https://other.invalid"}).json()["status"] == "ok"
        connector.assert_called_once_with("node.example", port=None, timeout=4)
        assert connector.return_value.request.call_args.args == ("GET", "/pcp/0.5/healthz")
        assert c.get("/_cockpit/status").json()["probe"]["status"] == "ok"
        reply.status = 302
        assert check_https(cfg)["status"] == "failed"
        reply.status = 200
        reply.read.return_value = b"not a PCP health response"
        assert check_https(cfg)["status"] == "failed"
        connector.side_effect = TimeoutError
        assert check_https(cfg)["detail"] == "Timed out"
        for origin in [
            None,
            "http://localhost:8765",
            "https://node.example/other",
            "https://node.example?query=1",
        ]:
            assert check_https(replace(cfg, public_base_origin=origin))["status"] == "unconfigured"


def test_identify_grant_without_fetching_url(env, clock):
    cfg, s, c = env
    ws = s.create_workspace(slug="nordlicht05", name="Nordlicht")
    cap, grant = s.create_grant(ws.id, modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")

    def identify(cap):
        res = c.get("/_cockpit/identify", params={"digest": hash_cap(cap)})
        assert cap not in res.text and hash_cap(cap) not in res.text
        return res.json()

    assert identify(cap)["slug"] == "nordlicht05"
    assert identify(cap)["status"] == "Active"
    s.revoke_grant(str(grant.id))
    assert identify(cap)["status"] == "Revoked"
    expiring, _ = s.create_grant(ws.id, ttl_seconds=3)
    clock.advance(3)
    assert identify(expiring)["status"] == "Expired"
    assert identify("missing")["status"] == "Unknown"
    assert s.get_workspace_version(ws.id) == 0
    assert c.get("/_cockpit/status").json()["traffic"]["day"]["requests"] == 0


def test_inspector_and_policy_controls(env):
    cfg, s, c = env
    w = s.seed_nordlicht_v05_workspace()
    opts = c.get("/_cockpit/configuration").json()
    registry = {op["name"]: op["module"] for op in opts["registry"]}
    assert len(registry) == 21
    assert registry["job/submit"] == "lp.services"
    assert registry["work/claim"] == "lp.tasks"
    assert opts["env"]["PCP_MAX_BATCH_OPS"] == 10
    for value, expected in [("all", 200), ("bogus", 422)]:
        assert c.get("/_cockpit/policy", params={"wid": w.id, "value": value}).status_code == expected
    updated = s.get_workspace_by_slug(w.slug)
    assert updated.expect_policy == "all" and "quote_config" in updated.config
    with TestClient(create_app(cfg, storage=s)) as public:
        for route in ["status", "check", "configuration", "identify", "policy"]:
            assert public.get("/_cockpit/" + route).status_code == 404
