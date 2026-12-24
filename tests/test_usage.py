"""Only aggregate event types should reach the optional usage dashboard."""

import socket
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from pcp import usage
from pcp.usage_collector import accept, prune, read_snapshot, save


def test_usage_only_accepts_known_counters():
    totals = {}
    for raw in [
        b"private browser 1",
        b"new other 2",
        b"entry https 1",
        b"home browser 1 /private",
        b"source 192.0.2.1 1",
        b"read other 33",
        b"\x00",
    ]:
        assert not accept(totals, raw, 7200)
    assert not totals
    assert accept(totals, b"<190>Dec 24 09:00:00 pcpcount: home browser 1", 7201)
    assert accept(totals, b"read chatgpt 2", 7202)
    assert totals == {"7200": {"home.browser": 1, "read.chatgpt": 2}}


def test_rollover_and_restart(tmp_path):
    now = 720 * 3600 + 40
    state = {
        "hours": {"0": {"home.other": 1}, "3600": {"read.other": 2}},
        "github": [{"at": 3599}, {"at": 3600}],
        "start": 0,
    }
    p = tmp_path / "usage.json"
    save(p, state)
    with patch("pcp.usage_collector.time.time", return_value=now):
        state = read_snapshot(p)
    assert state == {"hours": {"3600": {"read.other": 2}}, "github": [{"at": 3600}], "start": 3600}
    assert not prune(state, now + 3600)["hours"]


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Local socket")
def test_counter_ignores_replays_and_emits_only_fixed_labels(tmp_path, monkeypatch):
    address = str(tmp_path / "bus")
    monkeypatch.setattr(usage, "SOCKET", address)
    usage.add("entry", "browser")
    store = SimpleNamespace(
        client=usage.actor({"user-agent": "ChatGPT-User/1.0 secret"}),
        active_once=False,
        external_once=False,
        panel_request=False,
    )
    plan = SimpleNamespace(opts=SimpleNamespace(dry_run=False), ops=[SimpleNamespace(slot=1, access="write")])
    result = SimpleNamespace(
        code="BATCH_EXECUTED", receipt_stored=True, slots=[SimpleNamespace(slot=1, status="OK")]
    )
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as bus:
        bus.bind(address)
        bus.settimeout(0.5)
        usage.batch(store, plan, result)
        assert [bus.recv(150) for _ in range(3)] == [
            b"write chatgpt 1",
            b"active chatgpt 1",
            b"external chatgpt 1",
        ]
        result.code = "ALREADY_APPLIED"
        usage.batch(store, plan, result)
        usage.add("anything", "browser")
        usage.add("new", "unknown")
        bus.setblocking(False)
        with pytest.raises(BlockingIOError):
            bus.recv(100)
