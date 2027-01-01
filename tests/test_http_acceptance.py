"""HTTP acceptance tests H01–H23 for PCP 0.4 + NBL 0.1 (§§54–55)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import re
import sqlite3
from html.parser import HTMLParser


class _NavHTMLInspector(HTMLParser):
    """Verify H23 & H14: navigation <a> sits inside <article><ul><li>, NOT in <pre>, and text == href."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.anchors: list[dict[str, object]] = []
        self._cur_anchor: dict[str, object] | None = None

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower()
        self.stack.append(t)
        if t == "a":
            href = dict(attrs).get("href", "")
            self._cur_anchor = {
                "href": href,
                "text": "",
                "in_article": "article" in self.stack,
                "in_ul_li": "ul" in self.stack and "li" in self.stack,
                "in_pre": "pre" in self.stack,
            }

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if t == "a" and self._cur_anchor is not None:
            self.anchors.append(self._cur_anchor)
            self._cur_anchor = None
        if self.stack and self.stack[-1] == t:
            self.stack.pop()

    def handle_data(self, data: str):
        if self._cur_anchor is not None:
            self._cur_anchor["text"] = str(self._cur_anchor["text"]) + data


def test_h01_head_zero_db_access(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]
    unknown = "/0.4/ZZZZZZZZZZZZZZZZZZZZZZ"

    for url in [
        base,
        unknown,
        f"{base}/n/HEADNONCE0000001/b/note/add/MustNotSave",
        f"{unknown}/n/HEADNONCE0000002/b/note/add/MustNotSave",
        f"{base}/n/HEADNONCE0000003/b/ticket/confirm/t_AAAAAAAAAAAAAAAAAAAAAA",
    ]:
        r = c.head(url)
        assert r.status_code == 200
        assert r.text == ""

    # Confirm nothing was written or consumed
    _, snap = pcp_env["store"].read_entry_snapshot(pcp_env["rw_cap"])
    assert snap.workspace.version == 0
    assert len(snap.notes) == 0


def test_h02_h03_content_negotiation_and_406(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]

    # Add one note so HTML & Markdown IDs can be compared
    assert c.get(f"{base}/n/NEG0000000000001/b/note/add/Negotiation%20check").status_code == 200

    # H02: No Accept, */*, and equal preference tie -> HTML
    for hdrs in [{}, {"Accept": "*/*"}, {"Accept": "text/html, text/markdown"}]:
        r = c.get(base, headers=hdrs)
        assert r.status_code == 200
        assert r.headers["content-type"] == "text/html; charset=utf-8"
        assert "Accept" in r.headers["vary"]
        assert "User-Agent" in r.headers["vary"]
        assert "private, no-store" in r.headers["cache-control"]

    # H03: Strictly higher markdown q -> Markdown with same IDs
    r_md = c.get(base, headers={"Accept": "text/markdown, text/html;q=0.4"})
    assert r_md.status_code == 200
    assert r_md.headers["content-type"] == "text/markdown; charset=utf-8"
    assert "note.1" in r_md.text

    # H03: Unacceptable media type -> 406 BEFORE execution
    r_406 = c.get(
        f"{base}/n/NEG0000000000002/b/note/add/MustNotRun",
        headers={"Accept": "application/json"},
    )
    assert r_406.status_code == 406
    assert len(pcp_env["store"].read_entry_snapshot(pcp_env["rw_cap"])[1].notes) == 1

    # q=nan is not a qvalue: float("nan") passes q < 0 and q > 1 checks,
    # and used to fall through to Markdown, even when Markdown had q=0.
    for accept in [
        "text/html;q=nan",
        "text/html;q=nan, text/markdown;q=0",
        "text/markdown;q=nan, text/html;q=0",
    ]:
        r_nan = c.get(base, headers={"Accept": accept})
        assert r_nan.status_code == 406, accept


def test_h04_raw_path_byte_preservation_p04_p05(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]

    r1 = c.get(f"{base}/n/H04NONCE00000001/b/note/add/A%2F--%2FB")
    assert r1.status_code == 200
    _, _, n1 = pcp_env["store"].read_object(pcp_env["rw_cap"], "note", 1)
    assert n1.content == "A/--/B"

    r2 = c.get(f"{base}/n/H04NONCE00000002/b/note/add/%252F")
    assert r2.status_code == 200
    _, _, n2 = pcp_env["store"].read_object(pcp_env["rw_cap"], "note", 2)
    assert n2.content == "%2F"


def test_h05_missing_raw_path_501_and_400_checks(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]
    app = pcp_env["app"]

    # Missing raw_path on ASGI scope -> 501 RAW_PATH_REQUIRED
    captured = {}

    async def _call_without_raw_path():
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "https",
            "path": f"{base}/n/H05NONCE00000001/b/note/add/Hello",
            "raw_path": None,
            "query_string": b"",
            "headers": [(b"host", b"node.example")],
        }

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                captured["status"] = msg["status"]
            elif msg["type"] == "http.response.body":
                captured["body"] = captured.get("body", b"") + msg.get("body", b"")

        await app(scope, receive, send)

    asyncio.run(_call_without_raw_path())
    assert captured["status"] == 501
    assert b"RAW_PATH_REQUIRED" in captured["body"]

    # Malformed percent escape -> 400
    assert c.get(f"{base}/n/H05NONCE00000002/b/note/add/%2").status_code == 400
    # Query strings are ignored (platform tracking params like ?source=chatgpt MUST NOT break PCP)
    r_plain_q = c.get(base)
    r_q = c.get(f"{base}?v=1")
    assert r_plain_q.status_code == 200
    assert r_q.status_code == 200
    assert "Nordlicht" in r_q.text
    # Request body -> 400
    assert c.request("GET", base, content=b"forbidden").status_code == 400
    # POST -> 405 with Allow: GET, HEAD
    r_405 = c.post(base)
    assert r_405.status_code == 405
    assert r_405.headers["allow"] == "GET, HEAD"


def test_h06_exact_url_length_1999_2000_2001(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]
    origin = pcp_env["settings"].public_base_origin  # "https://node.example" (20 bytes)

    def _build_path_of_total_url_len(target_len: int, nonce: str) -> str:
        prefix = f"{base}/n/{nonce}/b/note/add/"
        mid = "/--/note/add/"
        fixed_len = len(origin) + len(prefix) + len(mid)
        rem = target_len - fixed_len
        a_len = rem // 2
        b_len = rem - a_len
        assert 1 <= a_len <= 1024 and 1 <= b_len <= 1024
        return prefix + ("a" * a_len) + mid + ("b" * b_len)

    p1999 = _build_path_of_total_url_len(1999, "H06LEN0000001999")
    p2000 = _build_path_of_total_url_len(2000, "H06LEN0000002000")
    p2001 = _build_path_of_total_url_len(2001, "H06LEN0000002001")

    assert c.get(p1999).status_code == 200
    assert c.get(p2000).status_code == 200
    r2001 = c.get(p2001)
    assert r2001.status_code == 414
    assert "URI_TOO_LONG" in r2001.text


def test_h07_b_vs_batch_alias_and_hex_case_nonce_reuse(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]
    nonce = "H07NONCE00000001"

    r1 = c.get(f"{base}/n/{nonce}/b/note/add/A%2FB")
    assert r1.status_code == 200 and "BATCH_EXECUTED" in r1.text

    # Same program via /batch/ alias -> ALREADY_APPLIED
    r2 = c.get(f"{base}/n/{nonce}/batch/note/add/A%2FB")
    assert r2.status_code == 200 and "ALREADY_APPLIED" in r2.text

    # Altered hex case (%2F -> %2f) -> 409 NONCE_REUSE
    r3 = c.get(f"{base}/n/{nonce}/b/note/add/A%2fB")
    assert r3.status_code == 409 and "NONCE_REUSE" in r3.text


def test_h08_h09_h13_concurrent_writes_and_claims(pcp_env):
    store = pcp_env["store"]
    cap = pcp_env["rw_cap"]
    from pcp.nbl import STANDARD_REGISTRY, compile_program

    # H08: Concurrent identical write nonce
    prog = b"note/add/ConcurrentNote/--/task/add/ConcurrentTask/ref=@1"
    plan = compile_program(prog, STANDARD_REGISTRY).plan
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(
            store.execute_batch, cap=cap, nonce="H08CONC000000001", program_bytes=prog, plan=plan
        )
        f2 = pool.submit(
            store.execute_batch, cap=cap, nonce="H08CONC000000001", program_bytes=prog, plan=plan
        )
        res = [f1.result(), f2.result()]
    assert sorted(r.code for r in res) == ["ALREADY_APPLIED", "BATCH_EXECUTED"]
    assert len(store.read_entry_snapshot(cap)[1].notes) == 1

    # H09: Two concurrent different nonces with same expect/v1 -> one 200 v2, one 409 VERSION_CONFLICT
    p_exp = b"opt/expect/v1/--/note/add/RaceNote"
    plan_exp = compile_program(p_exp, STANDARD_REGISTRY).plan
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(
            store.execute_batch, cap=cap, nonce="H09RACE000000001", program_bytes=p_exp, plan=plan_exp
        )
        f2 = pool.submit(
            store.execute_batch, cap=cap, nonce="H09RACE000000002", program_bytes=p_exp, plan=plan_exp
        )
        res = [f1.result(), f2.result()]
    assert sorted((r.http_status, r.code) for r in res) == [
        (200, "BATCH_EXECUTED"),
        (409, "VERSION_CONFLICT"),
    ]

    # H13: Two concurrent dd/claim with distinct nonces -> one DD_CLAIMED, one 409 CLAIM_CONFLICT
    p_post = b"dd/post/ClaimMe"
    store.execute_batch(
        cap=cap,
        nonce="H13POST000000001",
        program_bytes=p_post,
        plan=compile_program(p_post, STANDARD_REGISTRY).plan,
    )
    p_claim = b"dd/claim/1"
    plan_claim = compile_program(p_claim, STANDARD_REGISTRY).plan
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(
            store.execute_batch, cap=cap, nonce="H13CLM0000000001", program_bytes=p_claim, plan=plan_claim
        )
        f2 = pool.submit(
            store.execute_batch, cap=cap, nonce="H13CLM0000000002", program_bytes=p_claim, plan=plan_claim
        )
        res = [f1.result(), f2.result()]
    assert sorted((r.http_status, r.code) for r in res) == [(200, "BATCH_EXECUTED"), (409, "CLAIM_CONFLICT")]


def test_h10_version_only_advances_on_real_data_change(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]
    cap = pcp_env["rw_cap"]

    # Seed note.1 and already-done task.1 -> v1
    assert c.get(f"{base}/n/H10SEED000000001/b/note/add/N1/--/task/add/T1/--/task/done/@2").status_code == 200
    assert pcp_env["store"].read_entry_snapshot(cap)[1].workspace.version == 1

    # Read-only batch, dry_run, UNCHANGED task/done, stage, cancel, second stage -> all stay at v1!
    assert c.get(f"{base}/n/H10READ000000001/b/note/read/1").status_code == 200
    assert c.get(f"{base}/n/H10DRYR000000001/b/opt/dry_run/--/note/add/NoOp").status_code == 200
    r_unch = c.get(f"{base}/n/H10UNCH000000001/b/task/done/1")
    assert r_unch.status_code == 200 and "UNCHANGED" in r_unch.text

    r_st1 = c.get(f"{base}/n/H10STG0000000001/b/note/stage_delete/1")
    t1 = re.search(r"(t_[A-Za-z0-9_-]{22})", r_st1.text).group(1)
    assert c.get(f"{base}/n/H10CAN0000000001/b/ticket/cancel/{t1}").status_code == 200

    r_st2 = c.get(f"{base}/n/H10STG0000000002/b/note/stage_delete/1")
    t2 = re.search(r"(t_[A-Za-z0-9_-]{22})", r_st2.text).group(1)
    assert pcp_env["store"].read_entry_snapshot(cap)[1].workspace.version == 1

    # Receipts exist for completed write plans (stage, cancel, unchanged)
    assert c.get(f"{base}/receipt/H10STG0000000001").status_code == 200
    assert c.get(f"{base}/receipt/H10CAN0000000001").status_code == 200
    assert c.get(f"{base}/receipt/H10UNCH000000001").status_code == 200
    # No receipt for pure read or dry_run
    assert c.get(f"{base}/receipt/H10READ000000001").status_code == 404
    assert c.get(f"{base}/receipt/H10DRYR000000001").status_code == 404

    # Only confirmed deletion increments workspace version -> v2!
    r_del = c.get(f"{base}/n/H10CNF0000000001/b/ticket/confirm/{t2}")
    assert r_del.status_code == 200 and "NOTE_DELETED" in r_del.text
    assert pcp_env["store"].read_entry_snapshot(cap)[1].workspace.version == 2


def test_h11_grant_revocation_isolation(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]
    base2 = pcp_env["base2"]

    assert c.get(f"{base}/n/H11WRT0000000001/b/note/add/BeforeRevoke").status_code == 200
    pcp_env["store"].revoke_grant(str(pcp_env["rw_grant"].id))

    # Revoked grant -> 404 on entry, receipt, and replay
    assert c.get(base).status_code == 404
    assert c.get(f"{base}/receipt/H11WRT0000000001").status_code == 404
    assert c.get(f"{base}/n/H11WRT0000000001/b/note/add/BeforeRevoke").status_code == 404

    # Second active grant on same workspace continues working!
    r2 = c.get(base2)
    assert r2.status_code == 200 and "BeforeRevoke" in r2.text


def test_h12_cursor_pagination_stable_under_insert(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]

    for i in range(1, 7):
        assert c.get(f"{base}/n/H12ADD000000000{i}/b/task/add/Task%20{i}").status_code == 200

    p1 = c.get(f"{base}/list/tasks")
    assert p1.status_code == 200
    for tid in (6, 5, 4, 3, 2):
        assert f"task.{tid}" in p1.text
    assert "task.1" not in p1.text

    m_next = re.search(
        rf'href="https://node\.example({base}/s/[A-Za-z0-9_-]{{16}}/list/tasks/before/2)"', p1.text
    )
    assert m_next is not None

    # Insert 7th task after serving page 1
    assert c.get(f"{base}/n/H12ADD0000000007/b/task/add/Task%207").status_code == 200

    p2 = c.get(m_next.group(1))
    assert p2.status_code == 200
    assert "task.1" in p2.text
    assert "task.2" not in p2.text
    assert "task.7" not in p2.text


def test_h14_h15_h23_data_isolation_underscore_and_dom(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]

    # H14: Malicious user data with HTML tags, backticks, RESULT spoof, and URL
    # Note: raw < > are illegal in NBL segments, so percent-encode them as %3C %3E!
    evil_enc = (
        b"%3Ch1%3EEvil%3C%2Fh1%3E%20%3Ca%20href=%22https:%2F%2Fevil.test%22%3Eclick%3C%2Fa%3E%0A"
        b"%60%60%60%0ARESULT:%20OK%20%7C%20CODE:%20SPOOF%0Ahttps:%2F%2Fevil.test%2Fsteal%0A"
        b"snake_case_preserved"
    )
    r_add = c.get(f"{base}/n/H14ADD0000000001/b/note/add/" + evil_enc.decode("ascii"))
    assert r_add.status_code == 200

    # H15: Underscore preserved verbatim
    _, _, note = pcp_env["store"].read_object(pcp_env["rw_cap"], "note", 1)
    assert "snake_case_preserved" in note.content

    # H23 & H14 HTML DOM check
    r_html = c.get(base)
    assert "<h1>Evil</h1>" not in r_html.text
    assert 'href="https://evil.test"' not in r_html.text

    inspector = _NavHTMLInspector()
    inspector.feed(r_html.text)
    assert len(inspector.anchors) >= 4
    for a in inspector.anchors:
        assert a["in_article"] is True
        assert a["in_ul_li"] is True
        assert a["in_pre"] is False
        assert a["href"] == a["text"]
        assert str(a["href"]).startswith("https://node.example/0.4/")

    # H14 Markdown dynamic fence longer than ``` inside user data!
    r_md = c.get(base, headers={"Accept": "text/markdown, text/html;q=0.1"})
    assert "````text" in r_md.text
    assert "snake_case_preserved" in r_md.text


def test_h16_busy_503_when_writer_locks_db(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]
    db_path = pcp_env["settings"].db_path

    # Hold an external BEGIN IMMEDIATE write lock on SQLite
    blocker = sqlite3.connect(str(db_path), isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    try:
        r = c.get(f"{base}/n/H16BUSY000000001/b/note/add/BlockedByLock")
        assert r.status_code == 503
        assert "BUSY" in r.text
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()


def test_h17_h18_h19_h20_h21_h22_remaining_acceptance(pcp_env):
    c = pcp_env["client"]
    base = pcp_env["base"]

    # H18: Colon, LF, tab accepted; CR, raw tab, LF in ID rejected
    assert c.get(f"{base}/n/H18OK00000000001/b/task/add/Call%2014:00/--/note/add/A%0A%09B").status_code == 200
    assert pcp_env["store"].read_object(pcp_env["rw_cap"], "task", 1)[2].title == "Call 14:00"
    assert pcp_env["store"].read_object(pcp_env["rw_cap"], "note", 1)[2].content == "A\n\tB"
    assert c.get(f"{base}/n/H18BAD0000000001/b/note/add/A%0DB").status_code == 400
    assert c.get(f"{base}/n/H18BAD0000000002/b/note/read/1%0A").status_code == 400

    # H19: Unicode search via HTTP
    assert (
        c.get(
            f"{base}/n/H19ADD0000000001/b/note/add/Kaffeebohnen/--/note/add/Stra%C3%9Fe/--/note/add/Cafe%CC%81"
        ).status_code
        == 200
    )
    assert (
        "@1 OK | note/search | note.2 | SEARCH_RESULT"
        in c.get(f"{base}/n/H19S010000000001/b/opt/view/receipt/--/note/search/kaffee").text
    )
    assert (
        "@1 OK | note/search | note.3 | SEARCH_RESULT"
        in c.get(f"{base}/n/H19S020000000001/b/opt/view/receipt/--/note/search/STRASSE").text
    )
    r_no_match = c.get(f"{base}/n/H19S030000000001/b/opt/view/receipt/--/note/search/Caf%C3%A9")
    assert "@1 OK | note/search | none | SEARCH_RESULT" in r_no_match.text
    assert "note.4" not in r_no_match.text

    # H20: Entry, help, batch, and receipt each offer 3 distinct valid 16-char NONCES
    for url in [base, f"{base}/help", f"{base}/receipt/H19ADD0000000001"]:
        m = re.search(r"NONCES: ([A-Za-z0-9_-]{16}) ([A-Za-z0-9_-]{16}) ([A-Za-z0-9_-]{16})", c.get(url).text)
        assert m is not None
        assert len({m.group(1), m.group(2), m.group(3)}) == 3

    # H17: Seeded read & receipt preserve EXECUTED_STATE alongside CURRENT_STATE
    r_rec = c.get(f"{base}/s/SEED000000000001/receipt/H18OK00000000001")
    assert r_rec.status_code == 200
    assert "EXECUTED_STATE: v1 | CURRENT_STATE: v2" in r_rec.text

    # H21: Consumed write nonce usable as read seed, rejected as different read-only batch (409), nested seed/batch rejected (404)
    used_nonce = "H18OK00000000001"
    assert c.get(f"{base}/s/{used_nonce}").status_code == 200
    r_reuse = c.get(f"{base}/n/{used_nonce}/b/note/read/1")
    assert r_reuse.status_code == 409 and "NONCE_REUSE" in r_reuse.text
    assert c.get(f"{base}/s/{used_nonce}/n/NEWNONCE00000001/b/note/read/1").status_code == 404
    assert c.get(f"{base}/s/{used_nonce}/s/SEED000000000002").status_code == 404

    # H22: Preview guard returns 204 with no body and private, no-store on ALL routes before DB access
    for path in [
        base,
        f"{base}/read/note/1",
        f"{base}/receipt/H18OK00000000001",
        f"{base}/n/H22PRV0000000001/b/note/add/PreviewMustNotWrite",
        f"{base}/n/H22PRV0000000002/batch/note/stage_delete/1",
    ]:
        rp = c.get(path, headers={"User-Agent": "Slackbot-LinkExpanding 1.0"})
        assert rp.status_code == 204
        assert rp.text == ""
        assert "no-store" in rp.headers["cache-control"]
    # Confirm PreviewMustNotWrite was NOT executed and nonce was NOT consumed
    assert c.get(f"{base}/receipt/H22PRV0000000001").status_code == 404
    assert c.get(base).status_code == 200
