from concurrent.futures import ThreadPoolExecutor
from time import sleep

import pytest
from server import MAX_WRITES, Pool
from starlette.testclient import TestClient

HOST = "https://pcp.example"
HEADERS = {"Origin": HOST, "X-PCP-Space": "1"}
MD = {"Accept": "text/markdown"}


def new(c):
    r = c.post("/play/api/new", headers=HEADERS)
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    return r.json()


def owner(c, s, action="state"):
    return c.post("/play/api/" + action, headers=HEADERS | {"X-PCP-Owner": s["owner"]})


def action(s, program, i=0, role="write"):
    return s["links"][role] + f"/n/{i:016}/b/" + program


def test_private_permissions_and_delete():
    with TestClient(Pool(HOST)) as c:
        a, b = new(c), new(c)
        assert a["ttl"] == 3600
        read, write = a["links"]["read"], a["links"]["write"]
        assert read != write and a["owner"] not in write
        assert owner(c, dict(owner=read.split("/")[-1])).status_code == 404
        assert owner(c, dict(owner=write.split("/")[-1]), "delete").status_code == 404
        program = "note/add/Caf%C3%A9%20x/--/task/add/Check"
        assert c.get(action(a, program, role="read"), headers=MD).status_code >= 400
        assert owner(c, a).json()["items"] == []
        req = action(a, program)
        assert c.head(req).status_code == 200
        assert c.get(req, headers={"Sec-Purpose": "prefetch"}).status_code == 204
        assert owner(c, a).json()["items"] == []
        with ThreadPoolExecutor(max_workers=4) as threads:
            results = list(threads.map(lambda _: c.get(req, headers=MD), range(4)))
        assert all(r.status_code == 200 for r in results)
        assert sum("ALREADY_APPLIED" in r.text for r in results) == 3
        assert "NONCE_REUSE" in c.get(action(a, "note/add/Other"), headers=MD).text
        assert c.get(write + "/receipt/0000000000000000", headers=MD).status_code == 200
        assert "Café x" in c.get(read, headers=MD).text
        assert "Café x" not in c.get(b["links"]["read"], headers=MD).text
        assert not owner(c, b).json()["items"]
        assert write not in c.get(read, headers=MD).text
        assert "note/add" not in c.get(read + "/help", headers=MD).text
        assert "note/add" in c.get(write + "/help", headers=MD).text
        assert c.get(action(a, "task/done/1", 1)).status_code == 200
        assert c.get(action(a, "dd/post/Hello", 2)).status_code == 200
        assert c.get(action(a, "dd/reply/1/Reply", 3)).status_code == 200
        state = owner(c, a).json()
        assert len(state["items"]) == 4 and state["writes"] == 4
        assert any(row["status"] == "DONE" for row in state["items"])
        assert owner(c, a, "delete").status_code == 200
        for path in (read, write, req, write + "/help"):
            assert c.get(path).status_code == 404
        assert owner(c, a).status_code == 404
        assert owner(c, b).status_code == 200


def test_limits_keep_reads_and_replays():
    with TestClient(Pool(HOST)) as c:
        s = new(c)
        for i in range(MAX_WRITES):
            response = c.get(action(s, "note/add/Hello", i), headers=MD)
            assert response.status_code == 200
        assert owner(c, s).json()["writes"] == MAX_WRITES
        r = c.get(action(s, "note/add/Extra", MAX_WRITES), headers=MD)
        assert r.status_code == 429 and "SPACE_FULL" in r.text
        assert "ALREADY_APPLIED" in c.get(action(s, "note/add/Hello"), headers=MD).text
        assert "Hello" in c.get(s["links"]["read"], headers=MD).text
        assert c.get(action(s, "note/read/1", 100)).status_code == 200


def test_lifetime_and_capacity():
    now = [0.0]
    app = Pool(HOST, maximum=1, clock=lambda: now[0])
    with TestClient(app) as c:
        s = new(c)
        assert c.post("/play/api/new", headers=HEADERS).status_code == 503
        now[0] = 3599.8
        assert c.get(action(s, "note/add/Last")).status_code == 200
        now[0] = 3600.0
        assert c.get(s["links"]["read"]).status_code == 404
        assert owner(c, s).status_code == 404
        assert not app.owners and not app.links
        assert new(c)["links"] != s["links"]


def test_idle_cleanup():
    app = Pool(HOST, ttl=1)
    with TestClient(app) as c:
        s = new(c)
        sleep(2.1)
        assert not app.owners and not app.links
        assert c.get(s["links"]["write"]).status_code == 404


def test_routes_and_resource_guards():
    with TestClient(Pool(HOST)) as c:
        assert c.get("/play/api/new").status_code == 405
        assert (
            c.post("/play/api/new", headers=HEADERS | {"Origin": "https://other.example"}).status_code == 403
        )
        assert c.post("/play/api/new", headers=HEADERS, content="x").status_code == 400
        for path in ("/_cockpit/state", "/pcp/admin", "/play/admin", "/play/0.5", "/play/0.4"):
            assert c.get(path).status_code == 404
        a = new(c)
        for program in (
            "mem/set/example/private",
            "note/stage_delete/1",
            "ticket/confirm/t_123",
            "weather/current/Oslo",
        ):
            assert c.get(action(a, program)).status_code >= 400
        assert c.get(action(a, "note/add/" + "a" * 1025)).status_code >= 400
        assert c.get(action(a, "/--/".join(["note/add/test"] * 6))).status_code >= 400
        assert c.get(action(a, "note/add/x" + "x" * 2020)).status_code == 414
        assert not owner(c, a).json()["items"]
        for _ in range(5):
            new(c)
        assert c.post("/play/api/new", headers=HEADERS).status_code == 429


def test_moderation_scope(tmp_path, monkeypatch):
    pytest.importorskip("pcp.moderation", reason="optional moderation service")
    key = tmp_path / "key"
    key.write_text("z" * 64)
    monkeypatch.setenv("PCP_BLOCK_KEY", str(key))
    with TestClient(Pool(HOST)) as c:
        a, b = new(c), new(c)
        ref = a["reference"]
        assert ref.startswith("W-") and b["reference"] != ref
        read, write = a["links"]["read"], a["links"]["write"]
        assert c.get("/play/0.5/" + ref).status_code == 404
        assert owner(c, dict(owner=ref)).status_code == 404
        for url in (
            read,
            write,
            read + "/help",
            action(a, "note/add/Sample"),
            write + "/receipt/0000000000000000",
        ):
            for media in ("text/html", "text/markdown"):
                r = c.get(url, headers={"Accept": media})
                assert r.status_code == 200 and r.headers["x-pcp-report-id"] == ref
                assert HOST + "/report#" + ref in r.text and "Report abuse" in r.text
                assert int(r.headers["content-length"]) == len(r.content)
        block = dict(reference=ref, reason="Example rule")
        assert c.post("/_block", json=block).status_code == 404
        assert c.get(read).status_code == 200
        assert c.post("/_block", json=block, headers={"X-PCP-Internal": key.read_text()}).json() == {
            "blocked": True
        }
        assert c.get(read).status_code == c.get(write).status_code == 404
        assert owner(c, a).status_code == 410 and owner(c, a).json()["reason"] == block["reason"]
        assert c.get(b["links"]["read"]).status_code == 200


def test_owner_observes_link_requests_and_commits_separately():
    with TestClient(Pool(HOST)) as c:
        room, peer = new(c), new(c)

        def activity():
            return owner(c, room).json()["activity"]

        read = room["links"]["read"]
        panel = action(room, "note/add/Sample/--/task/add/Check")
        assert c.get(panel, headers=MD | {"X-PCP-Panel": "1"}).status_code == 200
        assert c.head(read).status_code == 200
        assert c.get(read, headers={"Sec-Purpose": "prefetch"}).status_code == 204
        assert c.get(action(room, "note/add/Forbidden", 1, role="read"), headers=MD).status_code >= 400
        assert activity() == {"opened": [], "writes": 0}
        assert c.get(read, headers=MD).status_code == 200
        assert activity() == {"opened": ["read"], "writes": 0}
        assert c.get(action(room, "opt/dry_run/--/note/add/Preview", 2), headers=MD).status_code == 200
        assert c.get(action(room, "note/add/Abort/--/note/read/9999", 3), headers=MD).status_code == 404
        assert activity()["writes"] == 0
        url = action(room, "note/add/Reply", 4)
        assert c.get(url, headers=MD).status_code == 200
        assert "ALREADY_APPLIED" in c.get(url, headers=MD).text
        assert activity() == {"opened": ["read", "write"], "writes": 1}
        assert owner(c, room).json()["writes"] == 2
        assert owner(c, peer).json()["activity"] == {"opened": [], "writes": 0}
