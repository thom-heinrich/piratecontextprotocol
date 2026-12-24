"""Private rolling 30-day usage totals. Run with python -m pcp.usage_collector."""

import concurrent.futures
import json
import os
import re
import signal
import socket
import time
import urllib.request
from pathlib import Path

from pcp.usage import ACTORS, OPS, SOCKET, WEB

HOUR = 3600
HOURS = 30 * 24
SAMPLE = 600


def github(repo):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+", repo) or repo.endswith(("/.", "/..")):
        raise ValueError("Expected owner/repository")
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}",
        headers={"User-Agent": "PCP-aggregate-counts", "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=6) as res:
            data = json.loads(res.read(65536))
        return {"stars": int(data["stargazers_count"]), "forks": int(data["forks_count"])}
    except (OSError, ValueError, TypeError, KeyError):
        return None


def accept(totals, message, timestamp):
    # nginx's fixed syslog envelope is discarded. Only enumerated keys survive.
    if message.startswith(b"<"):
        head, sep, body = message.partition(b"pcpcount: ")
        if not sep or len(head) > 48:
            return False
        message = body
    m = re.fullmatch(rb"([A-Za-z]+) ([a-z]+) (10|[1-9])", message.strip())
    if not m:
        return False
    event, group, n = m[1].decode(), m[2].decode(), int(m[3])
    if event not in WEB + OPS or group not in ACTORS:
        return False
    if event not in ("read", "write") and n != 1:
        return False
    at = str(int(timestamp) // 3600 * 3600)
    row = totals.setdefault(at, {})
    key = event + "." + group
    row[key] = row.get(key, 0) + n
    return True


def prune(data, now):
    cutoff = (int(now) // HOUR - HOURS + 1) * HOUR
    data["hours"] = {k: v for k, v in data["hours"].items() if cutoff <= int(k) <= now}
    data["github"] = [s for s in data["github"] if cutoff <= s["at"] <= now]
    data["start"] = max(data["start"], cutoff)
    return data


def read_snapshot(path):
    return prune(json.loads(Path(path).read_bytes()), int(time.time()))


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, separators=(",", ":"), sort_keys=True))
    temp.replace(path)


def run():
    os.umask(0o077)
    if not SOCKET:
        raise RuntimeError("Set PCP_USAGE_SOCKET to the collector socket path")
    path = Path(os.environ["PCP_USAGE_FILE"])
    repo = os.getenv("PCP_USAGE_REPO")
    now = int(time.time())
    if path.exists():
        data = read_snapshot(path)
        data["restarts"] += 1
    else:
        data = {"start": now, "updated": now, "hours": {}, "github": [], "restarts": 0}
    stop = False

    def stopped(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, stopped)
    signal.signal(signal.SIGINT, stopped)
    endpoint = Path(SOCKET)
    if endpoint.is_socket():
        endpoint.unlink()
    last = data["github"][-1]["at"] if data["github"] else 0
    flush = 0
    future = None
    with (
        socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as inbox,
        concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool,
    ):
        inbox.bind(SOCKET)
        endpoint.chmod(0o666)
        inbox.settimeout(0.5)
        try:
            while not stop:
                try:
                    message = inbox.recv(512)
                except TimeoutError:
                    message = None
                now = int(time.time())
                if message:
                    accept(data["hours"], message, now)
                if future and future.done():
                    result = future.result()
                    if result:
                        data["github"].append(dict(at=last, **result))
                    future = None
                    flush = 0
                if repo and not future and now >= last + SAMPLE:
                    last = now
                    future = pool.submit(github, repo)
                if now >= flush:
                    data["updated"] = now
                    save(path, prune(data, now))
                    flush = now + 15
        finally:
            endpoint.unlink(missing_ok=True)
            data["updated"] = int(time.time())
            save(path, prune(data, data["updated"]))


if __name__ == "__main__":
    run()
