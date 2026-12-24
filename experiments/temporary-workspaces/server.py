"""Anonymous one-hour PCP workspaces. Run in one isolated process with no data mount."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from pcp import usage
from pcp.app import PCPApplication
from pcp.config import Settings
from pcp.link import origin
from pcp.link.gateway import Window
from pcp.storage import BatchExecutionOutcome, GrantScope, Storage

TTL = 3600
MAX_SPACES = 80
MAX_WRITES = 40
MOUNT = "/play/0.5"
ENTRY = re.compile(rb"/play/0\.5/([A-Za-z0-9_-]{22})(?:/|$)")
MODULES = ("core.read", "core.next", "nbl.batch", "std.note", "std.task", "std.board")
OPS = frozenset(
    {
        "note/read",
        "note/add",
        "note/search",
        "task/read",
        "task/add",
        "task/done",
        "dd/post",
        "dd/read",
        "dd/reply",
    }
)
HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


class MemoryStore(Storage):
    """The last connection closing destroys this database, including receipts."""

    def __init__(self):
        key = secrets.token_hex(16)
        self.uri = f"file:space_{key}?mode=memory&cache=shared"
        self.active_once = self.external_once = False
        self.client = "other"
        self.panel_request = False
        self.link_writes = 0
        self.anchor = self._connect()
        try:
            # Only used by the base class for the package lookup path. Apps are disabled.
            super().__init__(Path("/tmp") / f"space_{key}.db")
        except Exception:
            self.anchor.close()
            raise

    def _connect(self):
        db = sqlite3.connect(self.uri, uri=True, isolation_level=None, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA max_page_count=192")
        return db

    def writes(self):
        return self.anchor.execute("SELECT COUNT(*) FROM receipts").fetchone()[0]

    def execute_batch(self, **args):
        # The pool serializes each space. Reads, previews and receipt replays still work at capacity.
        plan = args["plan"]
        if plan.is_mutating and not plan.opts.dry_run and self.writes() >= MAX_WRITES:
            if not self.anchor.execute("SELECT 1 FROM receipts WHERE nonce=?", (args["nonce"],)).fetchone():
                return BatchExecutionOutcome(
                    http_status=429, result="ERROR", code="SPACE_FULL", now_ts=self.clock()
                )
        outcome = super().execute_batch(**args)
        usage.batch(self, plan, outcome)
        if (
            not self.panel_request
            and outcome.receipt_stored
            and outcome.code in ("BATCH_EXECUTED", "BATCH_PARTIAL")
        ):
            self.link_writes += 1
        return outcome


class Space:
    def __init__(self, base, ttl, clock):
        self.base = base
        self.end = clock() + ttl
        self.utc_end = int(time.time() + ttl)
        self.owner = secrets.token_urlsafe(32)
        self.reference = "W-" + secrets.token_hex(12).upper()
        self.lock = asyncio.Lock()
        self.opened = self.used_by_assistant = False
        self.open_roles = set()
        self.store = MemoryStore()
        try:
            title = "Test workspace · expires " + datetime.fromtimestamp(self.utc_end, timezone.utc).strftime(
                "%H:%M UTC"
            )
            ws = self.store.create_workspace(slug="test", name=title)
            self.links = {}
            for key, modules in (("read", MODULES), ("write", MODULES + ("core.write",))):
                cap, _ = self.store.create_grant(
                    ws.id,
                    label=key,
                    modules=modules,
                    protocol_version="0.5",
                    scope=GrantScope(allowed_ops=OPS),
                    ttl_seconds=ttl,
                )
                self.links[key] = cap
            config = Settings(
                db_path=self.store.db_path,
                public_base_origin=base,
                mount_prefix="/play/0.4",
                mount_prefix_v05=MOUNT,
                max_batch_ops=5,
                reader_replay_ttl_seconds=0,
                handover_links=False,
            )
            self.app = PCPApplication(config, self.store)
        except Exception:
            self.store.anchor.close()
            raise

    def state(self):
        with closing(self.store._connect()) as db:
            items = [
                dict(row)
                for row in db.execute("""
                SELECT 'note' AS kind,id,content AS text,NULL AS status,created_at AS created FROM notes WHERE deleted=0
                UNION ALL SELECT 'task',id,title,status,created_at FROM tasks WHERE deleted=0
                UNION ALL SELECT 'post',id,content,status,created_at FROM board_posts WHERE deleted=0
                ORDER BY created DESC,id DESC
            """)
            ]
        return dict(
            version=self.store.get_workspace_version(1),
            items=items,
            writes=self.store.writes(),
            maximum=MAX_WRITES,
            activity={"opened": sorted(self.open_roles), "writes": self.store.link_writes},
        )

    def close(self):
        self.store.anchor.close()


def error(code, status):
    return JSONResponse({"error": code}, status_code=status, headers=HEADERS)


async def empty_body():
    return {"type": "http.request", "body": b"", "more_body": False}


class Pool:
    def __init__(self, base, *, ttl=TTL, maximum=MAX_SPACES, clock=time.monotonic):
        self.base = origin(base)
        self.ttl = ttl
        self.maximum = maximum
        self.clock = clock
        self.owners = {}
        self.notices = {}
        self.block_key = None
        if os.getenv("PCP_BLOCK_KEY"):
            from pcp.moderation import secret

            self.block_key = secret("PCP_BLOCK_KEY")
        self.links = {}
        self.create_limit = Window(6, 600)
        self.requests = Window(80, 10)
        self.global_requests = Window(120, 1)

    def forget(self, room):
        self.owners.pop(room.owner, None)
        for key in room.links.values():
            self.links.pop(key, None)
        room.close()

    async def block(self, ref, reason):
        room = next((room for room in self.owners.values() if room.reference == ref), None)
        if not room:
            return False
        async with room.lock:
            if room.owner not in self.owners or self.clock() >= room.end:
                return False
            self.notices[hashlib.sha256(room.owner.encode()).digest()] = (room.end, reason)
            self.forget(room)
            return True

    def sweep(self):
        for room in list(self.owners.values()):
            if self.clock() >= room.end and not room.lock.locked():
                self.forget(room)

    async def cleanup(self):
        while True:
            await asyncio.sleep(1)
            self.sweep()
            for digest, (end, _) in list(self.notices.items()):
                if self.clock() >= end:
                    del self.notices[digest]
            for window in (self.create_limit, self.requests, self.global_requests):
                if hasattr(window, "prune"):
                    window.prune()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                event = await receive()
                if event["type"] == "lifespan.startup":
                    timer = asyncio.create_task(self.cleanup())
                    await send({"type": "lifespan.startup.complete"})
                elif event["type"] == "lifespan.shutdown":
                    timer.cancel()
                    await asyncio.gather(timer, return_exceptions=True)
                    for room in list(self.owners.values()):
                        self.forget(room)
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return
        request = Request(scope, receive)
        response = await self.handle(request, send)
        if response is not None:
            await response(scope, receive, send)

    async def handle(self, request, send):
        raw = request.scope.get("raw_path", b"")
        if raw == b"/_block" and self.block_key:
            from pcp.moderation import block_request

            return await block_request(request, self.block_key, self.block)
        if raw == b"/healthz":
            return Response("ok", headers=HEADERS)
        if len(raw) + len(request.scope["query_string"]) > 2000:
            return error("URL_TOO_LONG", 414)
        ip = request.client.host if request.client else "unknown"
        if not self.global_requests.admit("*") or not self.requests.admit(ip):
            return error("SLOW_DOWN", 429)
        if request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers:
            return error("NO_BODY", 400)
        async for part in request.stream():
            if part:
                return error("NO_BODY", 400)
        self.sweep()
        if raw in (b"/play/api/new", b"/play/api/state", b"/play/api/delete"):
            if request.method != "POST":
                return error("METHOD_NOT_ALLOWED", 405)
            if (
                request.headers.get("origin") != self.base
                or request.headers.get("x-pcp-space") != "1"
                or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
                or request.scope["query_string"]
            ):
                return error("USE_THE_WORKSPACE_PAGE", 403)
            if raw == b"/play/api/new":
                if len(self.owners) >= self.maximum:
                    return error("BUSY", 503)
                if not self.create_limit.admit(ip):
                    return error("CREATE_LIMIT", 429)
                room = Space(self.base, self.ttl, self.clock)
                self.owners[room.owner] = room
                self.links.update(dict.fromkeys(room.links.values(), room))
                if usage.SOCKET:
                    usage.add("new", usage.actor(request.headers))
                links = {role: f"{self.base}{MOUNT}/{cap}" for role, cap in room.links.items()}
                return JSONResponse(
                    dict(
                        owner=room.owner,
                        reference=room.reference if self.block_key else None,
                        expires=room.utc_end,
                        ttl=self.ttl,
                        links=links,
                        **room.state(),
                    ),
                    headers=HEADERS,
                )
            owner = request.headers.get("x-pcp-owner", "")
            room = self.owners.get(owner)
            if not room:
                notice = self.notices.get(hashlib.sha256(owner.encode()).digest())
                if notice and self.clock() < notice[0]:
                    return JSONResponse(
                        {"error": "BLOCKED", "reason": notice[1]}, status_code=410, headers=HEADERS
                    )
                return error("NOT_FOUND", 404)
            async with room.lock:
                if room.owner not in self.owners or self.clock() >= room.end:
                    return error("NOT_FOUND", 404)
                if raw == b"/play/api/delete":
                    self.forget(room)
                    return JSONResponse(dict(deleted=True), headers=HEADERS)
                return JSONResponse(dict(remaining=room.end - self.clock(), **room.state()), headers=HEADERS)

        match = ENTRY.match(raw)
        if not match or not request.scope["path"].startswith(MOUNT + "/"):
            return error("NOT_FOUND", 404)
        room = self.links.get(match[1].decode("ascii"))
        if room is None:
            return error("NOT_FOUND", 404)
        async with room.lock:
            if room.owner not in self.owners or self.clock() >= room.end:
                return error("NOT_FOUND", 404)
            if self.block_key and request.method == "GET":
                from pcp.moderation import reporting_send

                send = reporting_send(send, self.base, room.reference)
            # The lock covers the entire request. The UI hint never authorizes a request.
            room.store.panel_request = request.headers.get("x-pcp-panel") == "1"
            if usage.SOCKET:
                room.store.client = usage.actor(request.headers)
            role = "read" if match[1].decode("ascii") == room.links["read"] else "write"

            async def observe(message):
                if (
                    message["type"] == "http.response.start"
                    and message["status"] == 200
                    and request.method == "GET"
                    and not room.store.panel_request
                ):
                    room.open_roles.add(role)
                    usage.visit(room, raw)
                await send(message)

            await room.app(request.scope, empty_body, observe)
        return None


if __name__ == "__main__":
    import uvicorn

    logging.getLogger("pcp.access").disabled = True
    uvicorn.run(
        Pool(os.environ["SPACE_ORIGIN"]),
        host=os.getenv("SPACE_BIND", "127.0.0.1"),
        port=8791,
        workers=1,
        ws="none",
        access_log=False,
        log_level="warning",
        timeout_keep_alive=5,
        limit_concurrency=128,
        server_header=False,
    )
