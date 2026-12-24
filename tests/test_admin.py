"""Human sign-in boundary. Agent requests must never inherit owner permissions."""

import io
import json
import re
import secrets
import stat

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.cli import main
from pcp.cockpit import owner_listener
from pcp.cockpit.account import REMEMBER_TTL, SESSION_TTL, Owner
from pcp.config import Settings
from pcp.storage import Storage

ORIGIN = "https://node.example"
ROOT = "/pcp/admin/"
API = ROOT + "_cockpit/"
HEADERS = {"Origin": ORIGIN}


@pytest.fixture
def admin(tmp_path):
    cfg = Settings(db_path=tmp_path / "node.db", public_base_origin=ORIGIN, mount_prefix="/pcp/0.4")
    now = [1_800_000_000]
    db = Storage(cfg.db_path, clock=lambda: now[0])
    password = secrets.token_urlsafe(30)
    owner = Owner(cfg.db_path, db.clock)
    owner.set_password(password, username="owner")
    with TestClient(create_app(cfg, storage=db), base_url=ORIGIN) as c:
        yield c, db, owner, password, now


def sign_in(c, password, remember=False, origin=ORIGIN):
    r = c.post(
        ROOT + "login",
        headers={"Origin": origin},
        json={
            "username": "owner",
            "password": password,
            "remember": remember,
        },
    )
    assert r.status_code == 204
    html = c.get(ROOT).text
    csrf = re.search(r'<meta name="pcp-admin" content="([^"]+)">', html)[1]
    return {"Origin": origin, "X-PCP-CSRF": csrf}, r.headers["set-cookie"]


def test_only_cli_can_set_up_owner(tmp_path, monkeypatch, capsys):
    path = tmp_path / "node.db"
    monkeypatch.setenv("PCP_DB_PATH", str(path))
    password = secrets.token_urlsafe(26)
    owner = Owner(path)
    cfg = Settings(db_path=path, public_base_origin=ORIGIN)
    with TestClient(create_app(cfg), base_url=ORIGIN) as c:
        assert c.get(ROOT).status_code == 404
        assert c.post(ROOT + "setup").status_code == 404
        assert not owner.path.exists()
        monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
        assert main(["admin", "setup", "--username", "owner", "--password-stdin"]) == 0
        assert stat.S_IMODE(owner.path.stat().st_mode) == 0o600
        assert password.encode() not in owner.path.read_bytes()
        assert b"$argon2id$" in owner.path.read_bytes()
        monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
        assert main(["admin", "setup", "--password-stdin"]) == 1
        sign_in(c, password)
        new = secrets.token_urlsafe(24)
        monkeypatch.setattr("sys.stdin", io.StringIO(new + "\n"))
        assert main(["admin", "reset-password", "--password-stdin"]) == 0
        assert c.get(API + "state").status_code == 401
        assert (
            c.post(
                ROOT + "login", headers=HEADERS, json={"username": "owner", "password": password}
            ).status_code
            == 401
        )
        sign_in(c, new)
        out = capsys.readouterr()
        assert all(p not in out.out + out.err for p in (new, password))


def test_anonymous_login_only(admin):
    c, db, _, _, _ = admin
    assert c.get(ROOT.rstrip("/"), follow_redirects=False).headers["location"] == ROOT
    for url in (ROOT, ROOT + "demo/"):
        page = c.get(url)
        assert page.status_code == 200 and "Sign in" in page.text and "pcp-admin" not in page.text
        assert "no-store" in page.headers["cache-control"]
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert "set-cookie" not in page.headers
    for resource in ("theme.js", "login.js", "login.css", "Angel-dark.webp"):
        assert c.get(ROOT + "_assets/" + resource).status_code == 200
    for suffix in (
        "_assets/index.html",
        "_assets/cockpit.js",
        "_cockpit/state",
        "_cockpit/activity",
        "_cockpit/status",
        "_cockpit/configuration",
        "demo/_cockpit/state",
        "demo/pcp/0.5",
        "_cockpit/apps/starter?app=weather",
    ):
        assert c.get(ROOT + suffix).status_code == 401
    assert c.post(API + "workspace", data={"name": "Test"}, headers=HEADERS).status_code == 401
    assert db.list_workspaces() == []
    assert c.get("/_cockpit/state").status_code == 404
    assert c.get("/_assets/index.html").status_code == 404


def test_session_and_csrf_boundary(admin):
    c, db, owner, password, _ = admin
    data = {"username": "owner", "password": password}
    assert c.post(ROOT + "login", json=data).status_code == 403
    assert c.post(ROOT + "login", json=data, headers={"Origin": "https://other.example"}).status_code == 403
    assert c.post(ROOT + "login", data=data, headers=HEADERS).status_code == 415
    assert c.post(ROOT + "login", json={**data, "password": "x" * 9000}, headers=HEADERS).status_code == 413
    headers, cookie = sign_in(c, password)
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Secure" in cookie
    assert "Path=/pcp/admin/" in cookie and "Max-Age" not in cookie
    token = c.cookies["pcp_admin"]
    assert token.encode() not in owner.path.read_bytes()
    assert c.get(API + "state").status_code == 200
    for route in ("workspace", "issue", "revoke", "links/compile", "policy", "apps/manage"):
        assert c.get(API + route, headers=headers).status_code == 405
    for wrong in [
        HEADERS,
        {**headers, "X-PCP-CSRF": "wrong"},
        {**headers, "Sec-Fetch-Site": "cross-site"},
        {**headers, "Origin": "https://another.example"},
    ]:
        assert c.post(API + "workspace", data={"name": "New"}, headers=wrong).status_code == 403
    assert db.list_workspaces() == []
    assert c.post(API + "workspace", data={"name": "Yeni"}, headers=headers).status_code == 200
    assert c.post(ROOT + "logout", headers=HEADERS).status_code == 403
    assert c.post(ROOT + "logout", headers=headers).status_code == 204
    assert "pcp_admin" not in c.cookies and not owner.session(token)
    assert c.get(API + "state").status_code == 401


@pytest.mark.parametrize("remember,lifetime", [(False, SESSION_TTL), (True, REMEMBER_TTL)])
def test_session_expiry_and_restart(admin, remember, lifetime):
    c, db, _, password, now = admin
    headers, cookie = sign_in(c, password, remember=remember)
    assert (f"Max-Age={REMEMBER_TTL}" in cookie) == remember
    now[0] += lifetime - 1
    with TestClient(create_app(c.app.settings, storage=db), base_url=ORIGIN) as restarted:
        restarted.cookies.update(c.cookies)
        assert restarted.get(API + "state").status_code == 200
        now[0] += 1
        assert restarted.post(API + "workspace", data={"name": "Old"}, headers=headers).status_code == 401
    assert c.get(API + "state").status_code == 401


def test_password_reset_revokes_every_session(admin):
    c, db, owner, password, _ = admin
    with TestClient(create_app(c.app.settings, storage=db), base_url=ORIGIN) as other:
        h1, _ = sign_in(c, password)
        h2, _ = sign_in(other, password, remember=True)
        assert h1 != h2
        assert other.post(ROOT + "logout", headers=h1).status_code == 403
        owner.set_password(secrets.token_urlsafe(30))
        assert other.get(API + "state").status_code == 401
        assert c.get(API + "state").status_code == 401


def test_credential_failures_throttled(admin):
    c, _, _, _, _ = admin
    for i in range(7):
        r = c.post(ROOT + "login", headers=HEADERS, json={"username": "owner", "password": "incorrect"})
        assert r.status_code == (401 if i < 6 else 429)
    assert c.get("/pcp").status_code == 200


def test_agent_operations_stay_independent(admin):
    c, db, _, password, _ = admin
    ws = db.create_workspace(slug="live", name="Workspace")
    headers, _ = sign_in(c, password)
    r = c.post(API + "issue", headers=headers, data={"wid": ws.id, "label": "Crew", "profile": "rw"})
    cap = r.json()["cap"]
    link = "/pcp/0.5/" + cap
    assert c.get("/pcp").status_code == 200
    assert c.post("/pcp").status_code == 405
    assert c.get("/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA").status_code == 404
    assert "cookie" not in c.build_request("GET", link).headers
    with TestClient(create_app(c.app.settings, storage=db), base_url=ORIGIN) as agent:
        assert "NOTE_CREATED" in agent.get(link + "/n/ABCDE01234567890/b/note/add/Test").text
        assert agent.get(API + "state").status_code == 401
        assert (
            c.post(API + "revoke", headers=headers, data={"wid": ws.id, "grant": r.json()["id"]}).status_code
            == 200
        )
        assert agent.get(link).status_code == 404


def test_demo_paths_and_app_lifecycle(admin):
    c, db, _, password, _ = admin
    ws = db.create_workspace(slug="owner", name="Owner")
    headers, _ = sign_in(c, password)
    assert (
        c.post(API + "apps/manage", headers=headers, data={"action": "install", "app": "weather"}).status_code
        == 200
    )
    draft = json.dumps({"label": "Test", "inputs": {"city": "Bremen"}, "fields": ["city"]})
    data = {"wid": ws.id, "draft": draft, "application": "weather"}
    assert "Bremen" in c.post(API + "links/preview", headers=headers, data=data).text
    cap = c.post(API + "links/compile", headers=headers, data=data).json()["cap"]
    assert "Bremen" in c.get("/pcp/0.5/" + cap).text
    assert c.get(API + "apps/starter?app=hello").status_code == 200
    sample = c.get(ROOT + "demo/_cockpit/state").json()
    assert sample["demo"]
    assert sample["prefix"] == ROOT + "demo/pcp/0.5"
    assert c.get(sample["prefix"] + "/healthz").json()["status"] == "ok"
    target = sample["prefix"] + "/" + sample["examples"]["1"]
    assert "Nordlicht" in c.get(target).text
    assert c.get(ROOT + "demo/_cockpit/revoke?wid=1&grant=1").status_code == 405
    assert len(db.list_grants()) == 1
    assert c.post(ROOT + "logout", headers=headers).status_code == 204
    assert c.get(target).status_code == 401


def test_origin_and_loopback_fallback(admin):
    c, db, _, password, _ = admin
    assert c.get("http://node.example" + ROOT).status_code == 403
    assert c.get("https://other.example" + ROOT).status_code == 403
    with TestClient(owner_listener(c.app.settings, db), base_url="http://127.0.0.1:8766") as local:
        assert "Sign in" in local.get("/").text
        assert local.get("/_cockpit/state").status_code == 404
        _, cookie = sign_in(local, password, origin="http://127.0.0.1:8766")
        assert "Secure" not in cookie
        assert local.get(API + "state").status_code == 200


def test_anything_is_an_owner_action(admin):
    c, db, _, password, _ = admin
    url = API + "apps/anything"
    payload = {
        "action": "install",
        "draft": json.dumps(
            {
                "id": "readings",
                "name": "Readings",
                "summary": "Current value",
                "url": "https://node.example/values",
                "fields": {"temp": ["reading", "temp"]},
            }
        ),
    }
    assert c.post(url, data=payload, headers=HEADERS).status_code == 401
    headers, _ = sign_in(c, password)
    assert c.post(url, data=payload, headers=HEADERS).status_code == 403
    assert c.get(url).status_code == 405
    assert c.post(url, data=payload, headers=headers).status_code == 200
    assert db.applications.get("readings").manifest.fields == ["temp"]
    assert c.post(ROOT + "demo/_cockpit/apps/anything", headers=headers, data=payload).status_code == 404


def test_mcp_catalog_is_an_owner_action(admin):
    c, _, _, password, _ = admin
    url = API + "apps/mcp"
    data = {"action": "discover", "draft": json.dumps({"url": "sample:inventory"})}
    assert c.post(url, data=data, headers=HEADERS).status_code == 401
    headers, _ = sign_in(c, password)
    assert c.post(url, data=data, headers=HEADERS).status_code == 403
    assert c.get(url).status_code == 405
    assert c.post(ROOT + "demo/_cockpit/apps/mcp", headers=headers, data=data).status_code == 404
    assert c.post(url, data=data, headers=headers).json()["tools"][0]["name"] == "get_stock"


def test_report_inbox_requires_admin_and_csrf(tmp_path, monkeypatch):
    key = tmp_path / "key"
    key.write_text("k" * 64)
    monkeypatch.setenv("PCP_REVIEW_KEY", str(key))
    cfg = Settings(db_path=tmp_path / "db", public_base_origin=ORIGIN)
    password = secrets.token_urlsafe(24)
    Owner(cfg.db_path).set_password(password, username="owner")

    def review(host, port, path, secret, data):
        assert (host, port, path, secret) == ("pcp-reports", 8792, "/_review", key.read_text())
        assert data == {"action": "count"}
        return 200, {"open": 2}

    monkeypatch.setattr("pcp.cockpit.admin.internal", review)
    with TestClient(create_app(cfg), base_url=ORIGIN) as c:

        def inbox(headers):
            return c.post(ROOT + "reports", headers=headers, json={"action": "count"})

        assert inbox(HEADERS).status_code == 401
        headers, _ = sign_in(c, password)
        assert "pcp-moderation" in c.get(ROOT).text
        assert inbox(HEADERS).status_code == 403
        assert inbox(headers).json() == {"open": 2}


def test_private_usage_requires_session_and_csrf(tmp_path, monkeypatch):
    import time

    p = tmp_path / "usage.json"
    now = int(time.time())
    p.write_text(json.dumps({"start": now, "updated": now, "github": [], "hours": {}}))
    monkeypatch.setenv("PCP_USAGE_FILE", str(p))
    cfg = Settings(db_path=tmp_path / "db", public_base_origin=ORIGIN)
    password = secrets.token_urlsafe(24)
    Owner(cfg.db_path).set_password(password, username="owner")
    with TestClient(create_app(cfg), base_url=ORIGIN) as c:
        assert c.post(ROOT + "usage", headers=HEADERS).status_code == 401
        headers, _ = sign_in(c, password)
        assert "pcp-usage" in c.get(ROOT).text
        assert c.post(ROOT + "usage", headers=HEADERS).status_code == 403
        assert c.post(ROOT + "usage", headers=headers).json()["hours"] == {}
        assert "pcp-usage" not in c.get(ROOT + "demo/").text
