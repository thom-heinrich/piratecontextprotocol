"""Conformance checks that run from the source checkout or the unpacked developer kit."""

import json
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from urllib.parse import quote

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

import pcp
from pcp.app import create_app
from pcp.applications.loader import starter
from pcp.applications.manifest import parse_manifest
from pcp.config import Settings
from pcp.identifiers import generate_nonce
from pcp.storage import Storage

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT if (ROOT / "try_it.py").exists() else ROOT / "kit"
SAMPLES = ROOT if KIT == ROOT else ROOT / "examples"


def test_installed_version():
    result = subprocess.run(
        [sys.executable, "-m", "pcp.cli", "--version"], capture_output=True, text=True, check=True
    )
    assert pcp.__version__ in result.stdout and "PCP 0.5" in result.stdout


@pytest.mark.parametrize("name", ["weather", "greetings", "counter", "relay"])
def test_example_contract(name):
    schema = json.loads((KIT / "manifest.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    path = SAMPLES / name / "manifest.yaml"
    source = path.read_text("utf-8") if path.exists() else starter(name)["manifest.yaml"]
    Draft202012Validator(schema).validate(yaml.safe_load(source))
    assert parse_manifest(source).id == name


@pytest.fixture
def relay(tmp_path):
    cfg = Settings(db_path=tmp_path / "node.db", mount_prefix="/pcp/0.4")
    db = Storage(cfg.db_path)
    ws = db.create_workspace(slug="relay", name="Live test", config={"expect_policy": "all"})
    db.applications.install(SAMPLES / "relay")

    def grant(label, public=True, writable=True):
        modules, scope = db.app_access("relay", writable=writable)
        if public:
            modules += ("core.attribution",)
        cap, _ = db.create_grant(ws.id, label=label, protocol_version="0.5", modules=modules, scope=scope)
        return cfg.normalized_prefix_v05 + "/" + cap

    with TestClient(create_app(cfg, storage=db), headers={"Accept": "text/markdown"}) as browser:
        yield browser, db, grant


def send(base, version, text, *, claimed=False):
    by = "opt/by/Impostor/--/" if claimed else ""
    return f"{base}/n/{generate_nonce()}/b/{by}opt/expect/v{version}/--/relay/send/{quote(text, safe='')}"


def messages(client, url):
    body = client.get(url).text
    return json.loads(re.search(r"^messages \| (.+)$", body, re.M)[1])


def test_only_public_grant_label_is_exposed(relay):
    c, db, grant = relay
    a, b, reader = grant("A"), grant("Private", False), grant("Observer", writable=False)
    assert "relay/send" not in c.get(reader + "/help").text
    assert c.get(send(reader, 0, "hidden")).status_code == 422
    assert c.get(send(a, 0, "Hello, Reykjavík / 港", claimed=True)).status_code == 200
    assert c.get(send(b, 1, "Got it")).status_code == 200
    assert messages(c, reader) == [
        {"from": "A", "number": 1, "text": "Hello, Reykjavík / 港"},
        {"from": None, "number": 2, "text": "Got it"},
    ]


def test_two_writers_race_and_recover(relay):
    c, db, grant = relay
    writers = {"Buyer": grant("Buyer"), "Dispatch": grant("Dispatch")}
    barrier = threading.Barrier(2)
    urls = {label: send(url, 0, label) for label, url in writers.items()}

    def attempt(label):
        barrier.wait(timeout=10)
        return c.get(urls[label])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict(zip(writers, pool.map(attempt, writers)))
    assert sorted(r.status_code for r in results.values()) == [200, 409]
    winner = next(w for w in writers if results[w].status_code == 200)
    loser = next(w for w in writers if w != winner)
    assert "VERSION_CONFLICT" in results[loser].text
    assert messages(c, writers[loser])[0]["from"] == winner
    assert "ALREADY_APPLIED" in c.get(urls[winner]).text
    assert c.get(send(writers[loser], 1, "Reply to " + winner)).status_code == 200
    final = messages(c, writers[winner])
    assert [row["from"] for row in final] == [winner, loser]
    assert final == messages(c, writers[loser])
    with closing(db._connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] == 2


def test_window_retains_monotonic_sequence(relay):
    client, _, grant = relay
    url = grant("Test")
    for n in range(10):
        assert client.get(send(url, n, str(n))).status_code == 200
    assert [m["number"] for m in messages(client, url)] == list(range(3, 11))


@pytest.mark.parametrize("sample", ["greetings", "weather", "counter", "relay"])
def test_try_it_local_browser_entry_and_cleanup(sample, tmp_path):
    """Start the installed launcher and fetch every printed link, without logging the links."""
    import os
    import signal
    import time
    import urllib.error
    import urllib.request

    env = dict(os.environ, PCP_DB_PATH=str(tmp_path / "must-not-use.db"))
    output = tmp_path / "output.txt"
    with output.open("w") as stream:
        process = subprocess.Popen(
            [sys.executable, "-B", str(KIT / "try_it.py"), sample],
            env=env,
            stdout=stream,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            expected = 2 if sample == "relay" else 1
            deadline = time.monotonic() + 15
            browser = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            while time.monotonic() < deadline and process.poll() is None:
                urls = re.findall(
                    r"http://127\.0\.0\.1:[0-9]+/pcp/0\.5/[A-Za-z0-9_-]{22}", output.read_text()
                )
                if len(set(urls)) == expected:
                    try:
                        for url in urls:
                            with browser.open(url, timeout=3) as response:
                                content = response.read().decode()
                                assert "STATE: v0" in content and sample + "/" in content
                        break
                    except urllib.error.URLError:
                        pass  # Links are printed just before Uvicorn starts accepting connections.
                time.sleep(0.08)
            else:
                pytest.fail("The temporary node did not serve every sample link")
        finally:
            if process.poll() is None:
                if os.name == "posix":
                    process.send_signal(signal.SIGINT)
                else:
                    process.terminate()
            try:
                _, errors = process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            output.unlink()
    if os.name == "posix":
        assert process.returncode == 0 and "Traceback" not in errors
    assert not (tmp_path / "must-not-use.db").exists()


def test_recorded_browser_trial_matches_receipts_and_readbacks():
    """Validate the sanitized field report independently of the live room, which was discarded."""
    report = json.loads(
        (ROOT / "docs/field-studies/browser-pair-2026-12-21.json").read_text(encoding="utf-8")
    )
    receipts, messages, observations = (
        report[key] for key in ("receipts", "messages", "browser_observations")
    )
    assert report["final_state"] == len(receipts) == len(messages) == 5
    assert len({r["grant_id"] for r in receipts}) == 2
    assert all(o["status"] == 200 for o in observations)
    writes = [o for o in observations if o["kind"] == "batch"]
    assert len(writes) == len(receipts)
    for i, (write, receipt, message) in enumerate(zip(writes, receipts, messages), start=1):
        assert write["version"] == i == receipt["state"] == message["number"]
        assert write["role"] == receipt["role"] == message["from"]
        assert receipt["operation"] == "relay/send"
        assert receipt["code"] == write["code"] == "BATCH_EXECUTED"
        after = [o for o in observations if o["version"] == i and o["at"] >= write["at"]]
        assert any(o["kind"] == "receipt" and o["role"] == write["role"] for o in after)
        peer = next(o for o in after if o["kind"] == "entry" and o["role"] != write["role"])
        if i < len(writes):
            assert peer["role"] == writes[i]["role"] and peer["at"] < writes[i]["at"]
    assert all("PP4WMZO" in m["text"] for m in messages)
    assert all("RD-JN26RI" in m["text"] for m in messages[-2:])


def test_offline_service_worker(tmp_path):
    result = subprocess.run(
        [sys.executable, str(SAMPLES / "service_worker.py")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == [
        "JOB: job.1 | SERVICE: short_note | STATUS: ACCEPTED",
        "JOB: job.1 | SERVICE: short_note | STATUS: SUCCEEDED",
    ]
    assert not list(tmp_path.iterdir())
