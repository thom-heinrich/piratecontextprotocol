"""Authenticated human UI under /pcp/admin. No authentication changes to the agent transport."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sqlite3
import time
from collections import deque
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)

from pcp.cockpit import STATIC, make_cockpit
from pcp.cockpit.account import ADMIN_PATH, REMEMBER_TTL, Owner
from pcp.link import origin as link_origin
from pcp.moderation import REVIEW, internal, payload, secret

COOKIE = "pcp_admin"
ASSETS = ADMIN_PATH + "/_assets/"
LOGIN_ASSETS = {
    "theme.js",
    "login.js",
    "login.css",
    "cockpit.css",
    "PCP-Wordmark.svg",
    "PCP-Logo-09.svg",
    "Angel-light.webp",
    "Angel-dark.webp",
    "Inter_400Regular.woff",
    "Inter_700Bold.woff",
    "DMMono_400Regular.woff",
    "BodoniModa_700Bold.woff",
}
HEADERS = {
    "Cache-Control": "no-store, private",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
}


def error(status: int, detail: str):
    return JSONResponse({"detail": detail}, status_code=status)


async def read_body(request, limit: int):
    result = bytearray()
    async for chunk in request.stream():
        if len(result) + len(chunk) > limit:
            return None
        result.extend(chunk)
    return bytes(result)


class WebAdmin:
    def __init__(self, cfg, store):
        self.cfg = cfg
        self.usage_file = os.getenv("PCP_USAGE_FILE")
        self.review_key = secret("PCP_REVIEW_KEY")
        self.headers = dict(HEADERS)
        csp = HEADERS["Content-Security-Policy"]
        self.headers["Content-Security-Policy"] = csp.replace(
            "connect-src 'self'", "connect-src 'self' ws" + link_origin()[4:] + "/link/files/v1"
        )
        self.owner = Owner(store.db_path, store.clock)
        self.cockpit = make_cockpit(cfg, store, protected=True)
        self.attempts = deque()
        self.verifying = asyncio.Lock()

    async def close(self):
        await self.cockpit.state.cleanup()

    async def __call__(self, scope, receive, send):
        async def secured(message):
            if message["type"] == "http.response.start":
                # Preserve the agent renderer's stricter sandbox on isolated demo requests.
                present = {k for k, _ in message["headers"]}
                message["headers"] = [
                    *message["headers"],
                    *[
                        (key.lower().encode(), value.encode())
                        for key, value in self.headers.items()
                        if key.lower().encode() not in present
                    ],
                ]
            await send(message)

        request = Request(scope, receive)
        path = scope["path"][len(ADMIN_PATH) :]
        if not self.owner.path.is_file():
            return await Response(status_code=404)(scope, receive, secured)
        try:
            response = await self.dispatch(request, path)
        except (sqlite3.Error, OSError):
            response = error(503, "Admin sign-in is unavailable.")
        if response is not None:
            return await response(scope, receive, secured)
        # Strip the prefix for Starlette routing only. The demo agent listener
        # needs both the original decoded path and the exact raw path.
        inner = dict(scope, root_path=ADMIN_PATH, app_root_path="", pcp_admin=True)
        if request.method == "POST":
            # Reuse FastAPI's argument validation without putting form data in URLs or logs.
            if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
                return await error(415, "Expected form data.")(scope, receive, secured)
            body = await read_body(request, 128 * 1024)
            if body is None:
                return await error(413, "Request too large.")(scope, receive, secured)
            inner["query_string"] = body
        await self.cockpit(inner, receive, secured)

    async def dispatch(self, request: Request, path: str):
        method = request.method
        origin = str(request.base_url).rstrip("/")
        host = request.url.hostname
        loopback = host in {"127.0.0.1", "localhost", "::1"}
        if not loopback:
            expected = self.cfg.public_base_origin
            if (
                request.url.scheme != "https"
                or not expected
                or origin != expected
                or urlsplit(expected).scheme != "https"
            ):
                return error(403, "Use the configured HTTPS address for this node.")
        if method not in ("GET", "POST", "HEAD"):
            return error(405, "Unsupported method.")
        if method == "POST":
            if (
                request.headers.get("origin") != origin
                or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
                or request.scope.get("query_string")
            ):
                return error(403, "Use this node's admin page.")
            if path == "/login":
                return await self.login(request)
        if method in ("GET", "HEAD"):
            if path in ("", "/demo"):
                return RedirectResponse(ADMIN_PATH + path + "/", status_code=308)
            if path.startswith("/_assets/") and path[len("/_assets/") :] in LOGIN_ASSETS:
                return FileResponse(STATIC / path[len("/_assets/") :])
        token = request.cookies.get(COOKIE, "")
        session = await asyncio.to_thread(self.owner.session, token)
        if method in ("GET", "HEAD") and path in ("/", "/demo/"):
            if not session:
                return FileResponse(STATIC / "login.html")
            html = (STATIC / "index.html").read_text("utf-8").replace("/_assets/", ASSETS)
            if self.usage_file and path == "/":
                html = html.replace("<head>", '<head><meta name="pcp-usage" content="enabled">')
            if self.review_key and path == "/":
                html = html.replace("<head>", '<head><meta name="pcp-moderation" content="enabled">')
            return HTMLResponse(
                html.replace("<head>", f'<head><meta name="pcp-admin" content="{session.csrf}">')
            )
        if not session:
            return error(401, "Sign in to manage this node.")
        if method == "POST":
            csrf = request.headers.get("x-pcp-csrf", "")
            if not csrf.isascii() or not secrets.compare_digest(csrf, session.csrf):
                return error(403, "Reload the admin page and try again.")
            if path == "/usage" and self.usage_file:
                from pcp.usage_collector import read_snapshot

                try:
                    snapshot = await asyncio.to_thread(read_snapshot, self.usage_file)
                    return JSONResponse(snapshot)
                except (OSError, ValueError, TypeError, KeyError):
                    return error(503, "Usage report unavailable.")
            if path == "/reports" and self.review_key:
                try:
                    data = await payload(request)
                    status, body = await asyncio.to_thread(
                        internal, "pcp-reports", 8792, REVIEW, self.review_key, data
                    )
                    return JSONResponse(body, status_code=status)
                except (ValueError, RecursionError):
                    return error(400, "Invalid report action.")
                except OSError:
                    return error(503, "Report inbox is unavailable.")
            if path == "/logout":
                await asyncio.to_thread(self.owner.logout, token)
                response = Response(status_code=204)
                response.delete_cookie(
                    COOKIE,
                    path=ADMIN_PATH + "/",
                    httponly=True,
                    secure=request.url.scheme == "https",
                    samesite="strict",
                )
                return response
        if not path.startswith(("/_cockpit/", "/demo/_cockpit/", "/_assets/", "/demo/pcp/")):
            return error(404, "Unknown admin page.")
        # The whole nested demo, including its disposable capabilities, is behind this check.
        return None

    async def login(self, request):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return error(415, "Expected JSON.")
        raw = await read_body(request, 8192)
        if raw is None:
            return error(413, "Request too large.")
        try:
            payload = json.loads(raw)
            name = payload["username"]
            password = payload["password"]
            if (
                not isinstance(name, str)
                or not isinstance(password, str)
                or len(name) > 64
                or len(password) > 1024
            ):
                raise ValueError
            password.encode("utf-8")
        except (ValueError, TypeError, KeyError, RecursionError):
            return error(400, "Enter a username and password.")
        remember = payload.get("remember") is True
        now = time.monotonic()
        client = request.client.host if request.client else ""
        while self.attempts and self.attempts[0][0] <= now - 60:
            self.attempts.popleft()
        if (
            len(self.attempts) >= 30
            or sum(ip == client for _, ip in self.attempts) >= 6
            or self.verifying.locked()
        ):
            return JSONResponse(
                {"detail": "Please wait a minute and try again."}, 429, headers={"Retry-After": "60"}
            )
        async with self.verifying:
            token = await asyncio.to_thread(self.owner.login, name, password, remember)
            if not token:
                self.attempts.append((now, client))
                return error(401, "Incorrect username or password.")
        response = Response(status_code=204)
        response.set_cookie(
            COOKIE,
            token,
            max_age=REMEMBER_TTL if remember else None,
            path=ADMIN_PATH + "/",
            secure=request.url.scheme == "https",
            httponly=True,
            samesite="strict",
        )
        return response
