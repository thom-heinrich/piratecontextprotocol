"""Optional aggregate usage counters. Only fixed labels and small counts cross the socket."""

from __future__ import annotations

import os
import socket

SOCKET = os.environ.get("PCP_USAGE_SOCKET")
ACTORS = ("chatgpt", "claude", "gemini", "perplexity", "grok", "crawler", "browser", "other", "panel")
ASSISTANTS = ACTORS[:5]
WEB = (
    "home",
    "quickstart",
    "guide",
    "page",
    "wheel",
    "source",
    "workspaceZip",
    "pdf",
    "fixtures",
    "markdown",
)
OPS = (
    "new",
    "opened",
    "entry",
    "active",
    "external",
    "assistant",
    "read",
    "write",
    "share",
    "fileRead",
    "node",
)


def actor(headers):
    ua = headers.get("user-agent", "").lower()
    if "pcp-overnight-check" in ua or "pcp-release-check" in ua:
        return "skip"
    if headers.get("x-pcp-panel") == "1":
        return "panel"
    for tokens, group in (
        (("chatgpt-user",), "chatgpt"),
        (("claude-user",), "claude"),
        (("googleagent-urlcontext", "gemini-user"), "gemini"),
        (("perplexity-user",), "perplexity"),
        (("grok-user",), "grok"),
        (("bot", "spider", "crawler", "facebookexternalhit", "preview"), "crawler"),
    ):
        if any(t in ua for t in tokens):
            return group
    if headers.get("sec-fetch-site") == "same-origin" and headers.get("sec-fetch-mode") == "cors":
        return "panel"
    return "browser" if "mozilla/" in ua else "other"


def add(event, group="other", count=1):
    if not SOCKET or group not in ACTORS or event not in OPS or not 1 <= count <= 10:
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.setblocking(False)
            sender.sendto(f"{event} {group} {count}".encode("ascii"), SOCKET)
    except OSError:
        pass  # A missing or full statistics socket must never interrupt a share.


def batch(store, plan, outcome):
    if (
        not SOCKET
        or store.client == "skip"
        or plan.opts.dry_run
        or outcome.code not in ("BATCH_EXECUTED", "BATCH_PARTIAL")
    ):
        return
    ok = {slot.slot for slot in outcome.slots if slot.status == "OK"}
    if not ok:
        return
    for kind in ("read", "write"):
        n = sum(op.slot in ok and op.access == kind for op in plan.ops)
        if n and (kind == "read" or outcome.receipt_stored):
            add(kind, store.client, n)
    if not store.active_once:
        store.active_once = True
        add("active", store.client)
    if not store.panel_request and not store.external_once:
        store.external_once = True
        add("external", store.client)


def visit(room, path):
    group = room.store.client
    if not SOCKET or group == "skip":
        return
    if group in ASSISTANTS and not room.used_by_assistant:
        room.used_by_assistant = True
        add("assistant", group)
    if path.rstrip(b"/").count(b"/") == 3:
        add("entry", group)
        if not room.opened:
            room.opened = True
            add("opened", group)
