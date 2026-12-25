"""Pure ASGI server for dual-version PCP 0.4 + PCP 0.5 Basic + NBL 0.1 (§§3–24, AP 1–4).

Features:
- Direct ASGI dispatch reading `scope["raw_path"]` verbatim (preserves %2F--%2F, %252F, %0A).
- Dual mounts `/pcp/0.4/{cap}` and `/pcp/0.5/{cap}` (or `/0.4` & `/0.5`) with strict version-bound grants.
- AP 1: UA-based content negotiation between Operator view (interactive links + handover URLs) and
  Reader view (non-interactive fetchers: zero `http` strings, opaque `op=<b64>` tokens, `Vary: Accept, User-Agent`).
- AP 2: Stateless `GET /g/<token>/<base64url-pfad>` -> `302 Location: /pcp/...` (strictly under `/pcp/`, no query forwarding).
- AP 3: 30-second in-memory replay cache for non-interactive reader UAs (keyed by UA prefix + media + raw path).
- AP 4: Structured per-request logging (timestamp, UA, path, status, response bytes, minted & used `/g/` tokens).
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from html import escape as html_escape
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.types import Receive, Scope, Send

from pcp import NBL_VERSION, PCP_LEGACY_VERSION, PCP_VERSION, __version__, usage
from pcp.config import Settings
from pcp.handover import (
    READER_NOTICE,
    ReaderReplayCache,
    decode_handover_path,
    is_valid_handover_token,
    mask_path_for_log,
    mask_token_for_log,
    reader_ua_prefix,
)
from pcp.history import read_history
from pcp.identifiers import (
    is_preview_user_agent,
    is_valid_cap,
    is_valid_nonce,
    is_valid_seed,
)
from pcp.metrics import Traffic, report_path
from pcp.nbl.compiler import compile_program
from pcp.nbl.types import MAX_INT64, Limits
from pcp.negotiate import (
    HTML_CONTENT_TYPE,
    HTML_MEDIA,
    MARKDOWN_CONTENT_TYPE,
    MARKDOWN_MEDIA,
    negotiate_media_type,
)
from pcp.probe import PROBE_HTML, PROBE_PATHS
from pcp.programs import (
    ProgramError,
    ProgramView,
    dispatch_program,
    parse_program_route,
)
from pcp.quickstart import build_quickstart_text
from pcp.render import (
    render_batch_outcome,
    render_diagnostic,
    render_entry,
    render_help,
    render_list,
    render_object,
    render_receipt_view,
)
from pcp.storage import Storage, epoch_to_iso
from pcp.v05.projection import (
    TokenFn,
    build_batch_page,
    build_diagnostic_page,
    build_entry_page,
    build_help_page,
    build_history_page,
    build_list_page,
    build_object_page,
    build_program_page,
    build_receipt_page,
)
from pcp.v05.render import render_v05_document

logger = logging.getLogger("pcp.access")
POSITIVE_INT_RE = re.compile(r"^[1-9][0-9]{0,18}$")

ROBOTS_TXT_BODY = (
    "User-agent: Google-Extended\n"
    "Allow: /\n"
    "Disallow:\n\n"
    "User-agent: GoogleAgent-URLContext\n"
    "Allow: /\n"
    "Disallow:\n\n"
    "User-agent: Googlebot\n"
    "Allow: /\n"
    "Disallow:\n\n"
    "User-agent: *\n"
    "Allow: /\n"
    "Disallow:\n"
)


@dataclass
class _RequestLogMeta:
    view: str = "operator"
    replay: str = "BYPASS"
    minted_g_tokens: list[str] = field(default_factory=list)
    used_g_token: str | None = None
    redirect_target: str | None = None
    cacheable: bool = False


def _content_type_for(media: str) -> str:
    return MARKDOWN_CONTENT_TYPE if media == MARKDOWN_MEDIA else HTML_CONTENT_TYPE


def _apply_pcp_headers(response: Response, settings: Settings, *, is_robots: bool = False) -> Response:
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if is_robots:
        return response
    response.headers["Vary"] = "Accept, User-Agent"
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; sandbox; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    if settings.x_robots_tag:
        response.headers["X-Robots-Tag"] = settings.x_robots_tag
    return response


def _resolve_origin(request: Request, settings: Settings) -> str:
    if settings.public_base_origin:
        return settings.public_base_origin
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


def _preview_request(request: Request, ua: str) -> bool:
    if is_preview_user_agent(ua):
        return True
    # Cover duplicate header lines, lists and combined Chromium prefetch/prerender hints.
    return any(
        token.strip().lower() in {"prefetch", "prerender", "preview"}
        for header in ("sec-purpose", "purpose", "x-purpose")
        for value in request.headers.getlist(header)
        for token in re.split("[,;]", value)
    )


def _parse_positive_int64(raw: str) -> int | None:
    if not POSITIVE_INT_RE.fullmatch(raw):
        return None
    val = int(raw)
    if val < 1 or val > MAX_INT64:
        return None
    return val


def _parse_pcp_route(raw_after_prefix: bytes) -> dict[str, Any] | None:
    """Strictly match PCP 0.4/0.5 routes on raw ASCII bytes (no trailing slashes on reads, no nested seeds)."""
    if not raw_after_prefix or not raw_after_prefix.startswith(b"/"):
        return None

    m_batch = re.match(
        rb"^/([A-Za-z0-9_-]{22})/n/([A-Za-z0-9_-]{16})/(?:b|batch)/(.*)$",
        raw_after_prefix,
        flags=re.DOTALL,
    )
    if m_batch:
        return {
            "kind": "batch",
            "cap": m_batch.group(1).decode("ascii"),
            "nonce": m_batch.group(2).decode("ascii"),
            "program_bytes": m_batch.group(3),
        }

    if raw_after_prefix.endswith(b"/"):
        return None

    try:
        raw_str = raw_after_prefix[1:].decode("ascii")
    except UnicodeDecodeError:
        return None

    parts = raw_str.split("/")
    if not parts or not is_valid_cap(parts[0]):
        return None
    cap = parts[0]
    rest = parts[1:]

    if not rest:
        return {"kind": "entry", "cap": cap, "seed": None}

    seed: str | None = None
    if rest[0] == "s":
        if len(rest) < 2 or not is_valid_seed(rest[1]):
            return None
        seed = rest[1]
        rest = rest[2:]
        if not rest:
            return {"kind": "entry", "cap": cap, "seed": seed}
        if rest[0] in ("s", "n"):
            return None

    if rest[0] == "lp":
        from pcp.lp_views import parse

        lp = parse(rest)
        return {"kind": "lp", "cap": cap, **lp} if lp else None

    if rest[0] == "p":
        req = parse_program_route(rest, seed is not None)
        return {"kind": "program", "cap": cap, "request": req} if req else None

    if rest[0] == "history":
        if len(rest) == 1:
            return {"kind": "history", "cap": cap, "before": None}
        if len(rest) == 3 and rest[1] == "before" and (cursor := _parse_positive_int64(rest[2])):
            return {"kind": "history", "cap": cap, "before": cursor}
        return None

    if rest == ["help"]:
        return {"kind": "help", "cap": cap, "seed": seed}

    if rest[0] == "list":
        if len(rest) == 2 and rest[1] in ("notes", "tasks", "board"):
            return {"kind": "list", "cap": cap, "seed": seed, "collection": rest[1], "before_id": None}
        if len(rest) == 4 and rest[1] in ("notes", "tasks", "board") and rest[2] == "before":
            bid = _parse_positive_int64(rest[3])
            if bid is None:
                return {"kind": "bad_id", "cap": cap, "seed": seed}
            return {"kind": "list", "cap": cap, "seed": seed, "collection": rest[1], "before_id": bid}
        return None

    if rest[0] == "read":
        if len(rest) == 3 and rest[1] in ("note", "task", "dd"):
            oid = _parse_positive_int64(rest[2])
            if oid is None:
                return {"kind": "bad_id", "cap": cap, "seed": seed}
            return {"kind": "read", "cap": cap, "seed": seed, "obj_type": rest[1], "obj_id": oid}
        return None

    if rest[0] == "receipt":
        if len(rest) == 2 and is_valid_nonce(rest[1]):
            return {"kind": "receipt", "cap": cap, "seed": seed, "nonce": rest[1]}
        return None

    return None


def _is_batch_path_text(path_after_prefix: str) -> bool:
    if re.match(r"^/[A-Za-z0-9_-]{22}/p/", path_after_prefix):
        return True
    return bool(
        re.match(r"^/[A-Za-z0-9_-]{22}/n/[A-Za-z0-9_-]{16}/(?:b|batch)/", path_after_prefix, flags=re.DOTALL)
    )


def _parse_handover_redirect(raw_path_bytes: bytes) -> tuple[str, str] | None:
    """Match `/g/<token>/<b64>` strictly (single-segment token + single-segment base64url payload)."""
    if not raw_path_bytes.startswith(b"/g/"):
        return None
    try:
        text = raw_path_bytes.decode("ascii")
    except UnicodeDecodeError:
        return None
    parts = text.split("/")
    # ['', 'g', token, b64]
    if len(parts) != 4 or parts[1] != "g" or not parts[2] or not parts[3]:
        return None
    return parts[2], parts[3]


class PCPApplication:
    """ASGI 3.0 application serving PCP 0.4, PCP 0.5 Basic, and AP 1–4 handover/reader views."""

    def __init__(
        self,
        settings: Settings,
        storage: Storage,
        *,
        token_fn: TokenFn | None = None,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.traffic = Traffic(storage.clock)
        self.publish_metrics = False
        self.admin = None
        self.token_fn = token_fn
        self.replay_cache = ReaderReplayCache(
            ttl_seconds=settings.reader_replay_ttl_seconds,
            max_entries=256,
        )
        self.prefix_v04 = settings.normalized_prefix
        self.prefix_v05 = settings.normalized_prefix_v05
        mounts: list[tuple[str, str, bytes]] = [
            ("0.5", self.prefix_v05, self.prefix_v05.encode("ascii")),
            ("0.4", self.prefix_v04, self.prefix_v04.encode("ascii")),
        ]
        mounts.sort(key=lambda item: len(item[2]), reverse=True)
        self.mounts = mounts

    def _match_mount_bytes(self, raw_path_bytes: bytes) -> tuple[str, str, bytes] | None:
        for proto_ver, prefix_str, prefix_bytes in self.mounts:
            if not prefix_bytes:
                return proto_ver, prefix_str, raw_path_bytes
            if raw_path_bytes.startswith(prefix_bytes + b"/"):
                return proto_ver, prefix_str, raw_path_bytes[len(prefix_bytes) :]
        return None

    def _match_mount_text(self, decoded_path: str) -> tuple[str, str, str] | None:
        for proto_ver, prefix_str, _ in self.mounts:
            if not prefix_str:
                return proto_ver, prefix_str, decoded_path
            if decoded_path.startswith(prefix_str + "/"):
                return proto_ver, prefix_str, decoded_path[len(prefix_str) :]
        return None

    def _make_response(
        self,
        content: str | bytes,
        *,
        status_code: int,
        media: str,
        extra_headers: dict[str, str] | None = None,
    ) -> Response:
        resp = Response(
            content=content,
            status_code=status_code,
            media_type=_content_type_for(media),
        )
        if extra_headers:
            for k, v in extra_headers.items():
                resp.headers[k] = v
        return _apply_pcp_headers(resp, self.settings)

    def _render_error(
        self,
        *,
        proto_ver: str,
        media: str,
        code: str,
        http_status: int,
        view_mode: str = "operator",
        meta: _RequestLogMeta | None = None,
        slot: int | None = None,
        current_state: int | None = None,
        expected_version: int | None = None,
        message: str = "",
        base_b: str | None = None,
        grant: Any = None,
        ws_name: str = "PCP",
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> Response:
        if head_only:
            return self._make_response("", status_code=http_status, media=media, extra_headers=extra_headers)
        if proto_ver == "0.5":
            page = build_diagnostic_page(
                code=code,
                http_status=http_status,
                settings=self.settings,
                now_ts=self.storage.clock(),
                slot=slot,
                current_state=current_state,
                expected_version=expected_version,
                message=message,
                base_b=base_b,
                grant=grant,
                ws_name=ws_name,
                token_fn=self.token_fn,
                reader_mode=(view_mode == "reader"),
            )
            if meta is not None and page.minted_g_tokens:
                meta.minted_g_tokens.extend(page.minted_g_tokens)
            body = render_v05_document(page, media=media, view_mode=view_mode)
        else:
            minted: list[str] = []
            body = render_diagnostic(
                media=media,
                code=code,
                slot=slot,
                current_state=current_state,
                expected_version=expected_version,
                message=message,
                base_b=base_b,
                view_mode=view_mode,
                handover_links=self.settings.handover_links,
                minted_tokens=minted,
            )
            if meta is not None and minted:
                meta.minted_g_tokens.extend(minted)
        return self._make_response(body, status_code=http_status, media=media, extra_headers=extra_headers)

    def _emit_access_log(
        self,
        *,
        method: str,
        raw_path_display: str,
        ua: str,
        response: Response,
        meta: _RequestLogMeta,
    ) -> None:
        """AP 4: Log timestamp, UA, path, status, response size, and minted/used /g/ tokens."""
        ts = epoch_to_iso(self.storage.clock())
        body_size = len(response.body) if isinstance(response.body, (bytes, bytearray)) else 0
        minted_str = (
            ",".join(mask_token_for_log(t) for t in meta.minted_g_tokens) if meta.minted_g_tokens else "-"
        )
        used_str = mask_token_for_log(meta.used_g_token) if meta.used_g_token else "-"
        safe_path = mask_path_for_log(raw_path_display)
        target_part = f" target={mask_path_for_log(meta.redirect_target)}" if meta.redirect_target else ""
        logger.info(
            "PCP_REQ ts=%s view=%s method=%s path=%s%s status=%d bytes=%d replay=%s minted_g_tokens=%s used_g_token=%s ua=%r",
            ts,
            meta.view,
            method,
            safe_path,
            target_part,
            response.status_code,
            body_size,
            meta.replay,
            minted_str,
            used_str,
            ua[:160],
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            stop = asyncio.Event()
            publisher = None
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    if self.publish_metrics:
                        publisher = asyncio.create_task(
                            self.traffic.publish(report_path(self.storage.db_path), stop)
                        )
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    if publisher is not None:
                        stop.set()
                        await publisher
                    if self.admin is not None:
                        await self.admin.close()
                    await send({"type": "lifespan.shutdown.complete"})
                    return
            return

        if scope["type"] != "http":
            return

        # Only the explicit admin namespace can reach the owner UI. No request
        # bodies, credentials or admin paths enter PCP dispatch, logs or metrics.
        if not scope.get("pcp_admin") and (
            scope["path"] == "/pcp/admin" or scope["path"].startswith("/pcp/admin/")
        ):
            if self.admin is None:
                from pcp.cockpit.admin import WebAdmin

                self.admin = WebAdmin(self.settings, self.storage)
            return await self.admin(scope, receive, send)

        request = Request(scope, receive=receive)
        ua = request.headers.get("user-agent", "-")
        ua_prefix = reader_ua_prefix(ua)
        view_mode = "reader" if ua_prefix is not None else "operator"
        meta = _RequestLogMeta(view=view_mode)
        raw_path_opt: bytes | None = request.scope.get("raw_path")
        decoded_path = str(request.scope.get("path", "/"))
        log_path = raw_path_opt.decode("ascii", errors="replace") if raw_path_opt else decoded_path

        try:
            response = await self._handle_http(
                request, ua=ua, ua_prefix=ua_prefix, view_mode=view_mode, meta=meta
            )
        except Exception:
            logger.exception("Unhandled error in PCP request handler")
            media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
            response = self._render_error(
                proto_ver="0.5",
                media=media,
                code="INTERNAL_ERROR",
                http_status=500,
                view_mode=view_mode,
                message="Internal server error.",
            )

        self._emit_access_log(
            method=request.method.upper(),
            raw_path_display=log_path,
            ua=ua,
            response=response,
            meta=meta,
        )
        if (
            usage.SOCKET
            and request.method == "GET"
            and response.status_code == 200
            and decoded_path.rstrip("/") in ("/pcp", "/pcp/0.4", "/pcp/0.5", "/pcp/probe")
        ):
            usage.add("node", usage.actor(request.headers))
        if meta.view != "infra":
            self.traffic.record(response.status_code, view_mode == "reader")
        await response(scope, receive, send)

    async def _handle_http(
        self,
        request: Request,
        *,
        ua: str,
        ua_prefix: str | None,
        view_mode: str,
        meta: _RequestLogMeta,
    ) -> Response:
        cfg = self.settings
        store = self.storage
        method = request.method.upper()

        # 1. Method check (§8: only GET and HEAD allowed)
        if method not in ("GET", "HEAD"):
            media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
            return self._render_error(
                proto_ver="0.5",
                media=media,
                code="METHOD_NOT_ALLOWED",
                http_status=405,
                view_mode=view_mode,
                message="Only GET and HEAD are supported.",
                extra_headers={"Allow": "GET, HEAD"},
            )

        raw_path_opt: bytes | None = request.scope.get("raw_path")
        decoded_path = str(request.scope.get("path", "/"))
        effective_path_bytes = raw_path_opt if raw_path_opt else decoded_path.encode("utf-8")

        # 2. AP 2: Stateless Operator-Link redirect GET /g/<token>/<base64url-pfad>
        #    Handled BEFORE query-string rejection so incoming query params are cleanly dropped (never forwarded!).
        if effective_path_bytes.startswith(b"/g/"):
            meta.view = "redirect"
            origin_size = len(_resolve_origin(request, cfg).encode("ascii", errors="replace"))
            if origin_size + len(effective_path_bytes) > cfg.max_url_bytes:
                return self._render_error(
                    proto_ver="0.5",
                    media=HTML_MEDIA,
                    code="URI_TOO_LONG",
                    http_status=414,
                    view_mode=view_mode,
                    head_only=(method == "HEAD"),
                )
            body_bytes = await request.body()
            cl_header = request.headers.get("content-length", "").strip()
            if (
                body_bytes
                or (cl_header.isdigit() and int(cl_header) > 0)
                or ("transfer-encoding" in request.headers)
            ):
                media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code="INVALID_REQUEST",
                    http_status=400,
                    view_mode=view_mode,
                    message="Request bodies are forbidden.",
                    head_only=(method == "HEAD"),
                )

            if method == "GET" and cfg.preview_guard and _preview_request(request, ua):
                meta.view = "preview"
                resp = Response(content="", status_code=204)
                return _apply_pcp_headers(resp, cfg)

            parsed_g = _parse_handover_redirect(effective_path_bytes)
            if parsed_g is None:
                media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    head_only=(method == "HEAD"),
                )
            g_token, b64_payload = parsed_g
            if not is_valid_handover_token(g_token):
                media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    head_only=(method == "HEAD"),
                )
            target = decode_handover_path(b64_payload, max_url_bytes=cfg.max_url_bytes)
            if target is None or self._match_mount_bytes(target.encode("ascii")) is None:
                media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    head_only=(method == "HEAD"),
                )

            meta.used_g_token = g_token
            meta.redirect_target = target
            resp = Response(content=b"", status_code=302, headers={"Location": target})
            return _apply_pcp_headers(resp, cfg)

        # 2c. Static checker-probe page (infrastructure; identical body for every
        #     UA class, deliberately NOT passed through the reader transformation).
        if decoded_path in PROBE_PATHS:
            meta.view = "probe"
            if method == "HEAD":
                resp = Response(content=b"", media_type=HTML_CONTENT_TYPE)
            else:
                resp = Response(content=PROBE_HTML, media_type=HTML_CONTENT_TYPE)
            return _apply_pcp_headers(resp, cfg)

        # 3. Infrastructure endpoints (/healthz, /robots.txt, public root info)
        health_paths = {"/healthz", f"{self.prefix_v04}/healthz", f"{self.prefix_v05}/healthz"}
        if decoded_path in health_paths:
            meta.view = "infra"
            resp = JSONResponse(
                {
                    "status": "ok",
                    "pcp": PCP_VERSION,
                    "supported_pcp": [PCP_LEGACY_VERSION, PCP_VERSION],
                    "nbl": NBL_VERSION,
                    "version": __version__,
                }
            )
            return _apply_pcp_headers(resp, cfg)

        robots_paths = {"/robots.txt", f"{self.prefix_v04}/robots.txt", f"{self.prefix_v05}/robots.txt"}
        if decoded_path in robots_paths:
            meta.view = "infra"
            resp = PlainTextResponse(ROBOTS_TXT_BODY, media_type="text/plain; charset=utf-8")
            return _apply_pcp_headers(resp, cfg, is_robots=True)

        public_roots = {"/", self.prefix_v04, self.prefix_v05}
        for pref in (self.prefix_v04, self.prefix_v05):
            if pref and "/" in pref.lstrip("/"):
                public_roots.add("/" + pref.lstrip("/").split("/", 1)[0])
        norm_decoded = decoded_path.rstrip("/") or "/"
        if norm_decoded in {(p.rstrip("/") or "/") for p in public_roots}:
            media = negotiate_media_type(request.headers.get("accept"))
            if media is None:
                return self._render_error(
                    proto_ver="0.5",
                    media=HTML_MEDIA,
                    code="NOT_ACCEPTABLE",
                    http_status=406,
                    view_mode=view_mode,
                )
            if method == "HEAD":
                return self._make_response("", status_code=200, media=media)
            origin_pub = _resolve_origin(request, cfg) if view_mode != "reader" else None
            quick = build_quickstart_text(
                origin=origin_pub,
                prefix_v05=self.prefix_v05,
                prefix_v04=self.prefix_v04,
                pcp_version=PCP_VERSION,
                legacy_version=PCP_LEGACY_VERSION,
                nbl_version=NBL_VERSION,
            )
            if view_mode == "reader":
                quick = f"{quick}\n{READER_NOTICE}"
            body = (
                f"# Pirate Context Protocol {PCP_VERSION}\n\n{quick}\n"
                if media == MARKDOWN_MEDIA
                else (
                    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
                    f"<title>PCP {PCP_VERSION}</title></head><body><main><article>"
                    f"<h1>Pirate Context Protocol {PCP_VERSION}</h1><pre>{html_escape(quick)}</pre>"
                    "</article></main></body></html>\n"
                )
            )
            return self._make_response(body, status_code=200, media=media)

        # 4. Reject request bodies (§8) — query strings are ignored by design:
        #    platform-injected tracking params (e.g. ?source=chatgpt, ?utm_*)
        #    MUST NOT affect PCP route matching, nonce validation, or execution.
        body_bytes = await request.body()
        cl_header = request.headers.get("content-length", "").strip()
        has_body = (
            bool(body_bytes)
            or (cl_header.isdigit() and int(cl_header) > 0)
            or ("transfer-encoding" in request.headers)
        )
        if has_body:
            media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
            return self._render_error(
                proto_ver="0.5",
                media=media,
                code="INVALID_REQUEST",
                http_status=400,
                view_mode=view_mode,
                message="Request bodies are forbidden in PCP.",
                head_only=(method == "HEAD"),
            )

        # 5. Enforce full ASCII URL length ceiling (2,000 ASCII bytes, §8, H06)
        origin = _resolve_origin(request, cfg)
        full_url_bytes = len(origin.encode("ascii", errors="replace")) + len(effective_path_bytes)
        if full_url_bytes > cfg.max_url_bytes:
            media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
            return self._render_error(
                proto_ver="0.5",
                media=media,
                code="URI_TOO_LONG",
                http_status=414,
                view_mode=view_mode,
                message=f"URL length {full_url_bytes} exceeds max_url_bytes={cfg.max_url_bytes}.",
                head_only=(method == "HEAD"),
            )

        # 6. Missing raw_path check on batch routes (§6.1, H05 -> 501 RAW_PATH_REQUIRED)
        if raw_path_opt is None or raw_path_opt == b"":
            matched_text = self._match_mount_text(decoded_path)
            if matched_text is not None:
                proto_ver_t, _pref_t, after_decoded = matched_text
                if _is_batch_path_text(after_decoded):
                    media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
                    return self._render_error(
                        proto_ver=proto_ver_t,
                        media=media,
                        code="RAW_PATH_REQUIRED",
                        http_status=501,
                        view_mode=view_mode,
                        message="ASGI scope['raw_path'] is required for batch routes.",
                        head_only=(method == "HEAD"),
                    )
            raw_path_bytes = decoded_path.encode("utf-8")
        else:
            raw_path_bytes = raw_path_opt

        matched = self._match_mount_bytes(raw_path_bytes)
        if matched is None:
            media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
            return self._render_error(
                proto_ver="0.5",
                media=media,
                code="NOT_FOUND",
                http_status=404,
                view_mode=view_mode,
                head_only=(method == "HEAD"),
            )
        proto_ver, mount_prefix, raw_after_prefix = matched

        route = _parse_pcp_route(raw_after_prefix)
        if route is None or (proto_ver == "0.4" and route["kind"] in {"history", "program", "lp"}):
            media = negotiate_media_type(request.headers.get("accept")) or HTML_MEDIA
            return self._render_error(
                proto_ver=proto_ver,
                media=media,
                code="NOT_FOUND",
                http_status=404,
                view_mode=view_mode,
                head_only=(method == "HEAD"),
            )

        kind = route["kind"]
        cap = route["cap"]
        base_b = f"{origin}{mount_prefix}/{cap}"

        # 7. Optional Preview Guard (H22): 204 with no body and private, no-store BEFORE DB access
        if method == "GET" and cfg.preview_guard and _preview_request(request, ua):
            meta.view = "preview"
            resp = Response(content="", status_code=204)
            return _apply_pcp_headers(resp, cfg)

        # 8. HEAD on any supported public route template (H01): 200 with NO body and NO DB access
        if method == "HEAD":
            if kind == "bad_id":
                return self._make_response("", status_code=400, media=HTML_MEDIA)
            media = negotiate_media_type(request.headers.get("accept"))
            if media is None:
                return self._make_response("", status_code=406, media=HTML_MEDIA)
            return self._make_response("", status_code=200, media=media)

        # 9. Content negotiation BEFORE workspace/batch execution (H03)
        media = negotiate_media_type(request.headers.get("accept"))
        if media is None:
            return self._render_error(
                proto_ver=proto_ver,
                media=HTML_MEDIA,
                code="NOT_ACCEPTABLE",
                http_status=406,
                view_mode=view_mode,
                message="Only text/html and text/markdown are supported.",
            )

        if kind == "bad_id":
            return self._render_error(
                proto_ver=proto_ver,
                media=media,
                code="INVALID_REQUEST",
                http_status=400,
                view_mode=view_mode,
                message="Invalid object ID.",
            )

        # 10. AP 3: 30s In-Memory Replay Cache for Non-Interactive Reader Fetchers
        replay_key: tuple[str, str, bytes] | None = None
        stamp = None
        batch_nonce = route["nonce"] if kind == "batch" else None
        if ua_prefix and kind not in {"history", "program", "lp"} and self.replay_cache.ttl_seconds > 0:
            stamp = store.reader_cache_stamp(cap, proto_ver, batch_nonce)
            if stamp is not None:
                replay_key = (ua_prefix, media, raw_path_bytes)
                cached = self.replay_cache.get(replay_key, now_ts=store.clock())
                if cached is not None and cached.stamp == stamp:
                    meta.replay = "HIT"
                    return Response(
                        content=cached.body, status_code=cached.status_code, headers=dict(cached.headers)
                    )
                meta.replay = "MISS"

        # 11. Authenticated route dispatch (strictly bound to proto_ver — §9.2)
        if proto_ver == "0.5" and kind in ("lp", "entry", "batch", "program"):
            # External application reads and directory lookups may block on network I/O.
            resp = await asyncio.to_thread(
                self._dispatch_v05, route=route, media=media, base_b=base_b, view_mode=view_mode, meta=meta
            )
        elif proto_ver == "0.5":
            resp = self._dispatch_v05(route=route, media=media, base_b=base_b, view_mode=view_mode, meta=meta)
        else:
            resp = self._dispatch_v04(route=route, media=media, base_b=base_b, view_mode=view_mode, meta=meta)

        # Never tag an old response with a new version or a changed policy.
        if (
            replay_key
            and stamp
            and meta.cacheable
            and resp.status_code == 200
            and store.reader_cache_stamp(cap, proto_ver, batch_nonce) == stamp
        ):
            self.replay_cache.put(
                replay_key,
                now_ts=store.clock(),
                status_code=resp.status_code,
                headers=list(resp.headers.items()),
                body=bytes(resp.body),
                stamp=stamp,
            )

        return resp

    def _dispatch_v04(
        self,
        *,
        route: dict[str, Any],
        media: str,
        base_b: str,
        view_mode: str,
        meta: _RequestLogMeta,
    ) -> Response:
        cfg = self.settings
        store = self.storage
        kind = route["kind"]
        cap = route["cap"]
        minted: list[str] = []

        if kind == "entry":
            res = store.read_entry_snapshot(cap, protocol_version="0.4")
            if res is None:
                return self._render_error(
                    proto_ver="0.4", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, snap = res
            body = render_entry(
                media=media,
                base_b=base_b,
                grant=grant,
                snap=snap,
                settings=cfg,
                now_ts=store.clock(),
                view_mode=view_mode,
                minted_tokens=minted,
            )
            meta.minted_g_tokens.extend(minted)
            meta.cacheable = True
            return self._make_response(body, status_code=200, media=media)

        if kind == "help":
            res = store.read_entry_snapshot(cap, protocol_version="0.4")
            if res is None:
                return self._render_error(
                    proto_ver="0.4", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, snap = res
            body = render_help(
                media=media,
                base_b=base_b,
                grant=grant,
                snap=snap,
                settings=cfg,
                now_ts=store.clock(),
                view_mode=view_mode,
                minted_tokens=minted,
            )
            meta.minted_g_tokens.extend(minted)
            meta.cacheable = True
            return self._make_response(body, status_code=200, media=media)

        if kind == "list":
            res = store.read_list_page(
                cap, route["collection"], before_id=route["before_id"], limit=5, protocol_version="0.4"
            )
            if res is None:
                return self._render_error(
                    proto_ver="0.4", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, ws, items, next_before = res
            body = render_list(
                media=media,
                base_b=base_b,
                grant=grant,
                ws=ws,
                collection=route["collection"],
                items=items,
                next_before_id=next_before,
                settings=cfg,
                now_ts=store.clock(),
                view_mode=view_mode,
                minted_tokens=minted,
            )
            meta.minted_g_tokens.extend(minted)
            meta.cacheable = True
            return self._make_response(body, status_code=200, media=media)

        if kind == "read":
            res = store.read_object(cap, route["obj_type"], route["obj_id"], protocol_version="0.4")
            if res is None:
                return self._render_error(
                    proto_ver="0.4", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, snap, obj = res
            ws = snap.workspace
            if obj is None:
                return self._render_error(
                    proto_ver="0.4",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    meta=meta,
                    current_state=ws.version,
                    base_b=base_b,
                )
            body = render_object(
                media=media,
                base_b=base_b,
                grant=grant,
                ws=ws,
                obj_type=route["obj_type"],
                obj=obj,
                settings=cfg,
                now_ts=store.clock(),
                view_mode=view_mode,
                minted_tokens=minted,
            )
            meta.minted_g_tokens.extend(minted)
            meta.cacheable = True
            return self._make_response(body, status_code=200, media=media)

        if kind == "receipt":
            res = store.read_receipt(cap, route["nonce"], protocol_version="0.4")
            if res is None:
                return self._render_error(
                    proto_ver="0.4", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, snap, rec = res
            if rec is None:
                return self._render_error(
                    proto_ver="0.4",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    meta=meta,
                    current_state=snap.workspace.version,
                    base_b=base_b,
                )
            body = render_receipt_view(
                media=media,
                base_b=base_b,
                grant=grant,
                snap=snap,
                rec=rec,
                settings=cfg,
                view_mode=view_mode,
                minted_tokens=minted,
            )
            meta.minted_g_tokens.extend(minted)
            meta.cacheable = True
            return self._make_response(body, status_code=200, media=media)

        if kind == "batch":
            grant = store.authenticate_cap(cap, protocol_version="0.4")
            if grant is None:
                return self._render_error(
                    proto_ver="0.4", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            if "nbl.batch" not in grant.module_set:
                return self._render_error(
                    proto_ver="0.4",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    meta=meta,
                    base_b=base_b,
                )

            reg = grant.allowed_registry()
            comp = compile_program(
                route["program_bytes"],
                reg,
                Limits(
                    max_batch_ops=cfg.max_batch_ops,
                    max_text_bytes=cfg.max_text_bytes,
                    max_program_bytes=cfg.max_url_bytes,
                ),
            )
            if not comp.ok:
                assert comp.diagnostic is not None
                snap_res = store.read_entry_snapshot(cap, protocol_version="0.4")
                cur_state = snap_res[1].workspace.version if snap_res else None
                return self._render_error(
                    proto_ver="0.4",
                    media=media,
                    code=comp.diagnostic.code,
                    http_status=comp.diagnostic.http_status,
                    view_mode=view_mode,
                    meta=meta,
                    slot=comp.diagnostic.slot,
                    current_state=cur_state,
                    message=comp.diagnostic.message,
                    base_b=base_b,
                )

            assert comp.plan is not None
            outcome = store.execute_batch(
                cap=cap,
                nonce=route["nonce"],
                program_bytes=route["program_bytes"],
                plan=comp.plan,
                protocol_version="0.4",
            )
            body = render_batch_outcome(
                media=media,
                base_b=base_b,
                grant=grant,
                nonce=route["nonce"],
                outcome=outcome,
                settings=cfg,
                view_mode=view_mode,
                minted_tokens=minted,
            )
            meta.minted_g_tokens.extend(minted)
            if outcome.http_status == 200:
                # Committed writes are never response-cached: §6.2 receipt replay
                # governs duplicates (ALREADY_APPLIED / 409 NONCE_REUSE). Read-only
                # and dry-run batches may be response-cached (state-version guard).
                meta.cacheable = not outcome.receipt_stored
            return self._make_response(body, status_code=outcome.http_status, media=media)

        return self._render_error(
            proto_ver="0.4", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
        )

    def _dispatch_v05(
        self,
        *,
        route: dict[str, Any],
        media: str,
        base_b: str,
        view_mode: str,
        meta: _RequestLogMeta,
    ) -> Response:
        cfg = self.settings
        store = self.storage
        kind = route["kind"]
        cap = route["cap"]
        reader = view_mode == "reader"

        if kind == "lp":
            from pcp.lp_views import render_lp

            page = render_lp(
                store=store,
                cap=cap,
                action=route["action"],
                target=route["target"],
                base_b=base_b,
                settings=cfg,
                token_fn=self.token_fn,
                reader_mode=reader,
            )
            if page is None:
                return self._render_error(
                    proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
            )

        if kind == "program":
            req = route["request"]
            try:
                grant, result = dispatch_program(store, cap, req, cfg)
            except ProgramError as exc:
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code=exc.code,
                    http_status=exc.status,
                    slot=exc.slot,
                    view_mode=view_mode,
                )
            headers = {}
            if isinstance(result, ProgramView):
                page = build_program_page(
                    base_b=base_b,
                    grant=grant,
                    view=result,
                    settings=cfg,
                    now_ts=store.clock(),
                    token_fn=self.token_fn,
                    reader_mode=reader,
                )
                if req.action in {"new", "put", "seal"}:
                    headers["Location"] = f"{self.prefix_v05}/{cap}/p/{result.short}"
            else:
                page = build_batch_page(
                    base_b=base_b,
                    grant=grant,
                    outcome=result,
                    settings=cfg,
                    now_ts=store.clock(),
                    token_fn=self.token_fn,
                    reader_mode=reader,
                )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
                extra_headers=headers,
            )

        if kind == "history":
            history = read_history(store, cap, route["before"])
            if history is None:
                return self._render_error(
                    proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, ws, entries, next_before = history
            page = build_history_page(
                base_b=base_b,
                grant=grant,
                ws=ws,
                entries=entries,
                before=route["before"],
                next_before=next_before,
                settings=cfg,
                now_ts=store.clock(),
                token_fn=self.token_fn,
                reader_mode=reader,
            )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
            )

        if kind == "entry":
            res = store.read_entry_snapshot(cap, protocol_version="0.5")
            if res is None:
                return self._render_error(
                    proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, snap = res
            page = build_entry_page(
                base_b=base_b,
                grant=grant,
                snap=snap,
                settings=cfg,
                now_ts=store.clock(),
                token_fn=self.token_fn,
                reader_mode=reader,
            )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            meta.cacheable = True
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
            )

        if kind == "help":
            res = store.read_entry_snapshot(cap, protocol_version="0.5", run_application=False)
            if res is None:
                return self._render_error(
                    proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, snap = res
            page = build_help_page(
                base_b=base_b,
                grant=grant,
                snap=snap,
                settings=cfg,
                now_ts=store.clock(),
                token_fn=self.token_fn,
                reader_mode=reader,
            )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            meta.cacheable = True
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
            )

        if kind == "list":
            res = store.read_list_page(
                cap, route["collection"], before_id=route["before_id"], limit=5, protocol_version="0.5"
            )
            if res is None:
                return self._render_error(
                    proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, ws, items, next_before = res
            page = build_list_page(
                base_b=base_b,
                grant=grant,
                ws=ws,
                collection=route["collection"],
                items=items,
                next_before_id=next_before,
                settings=cfg,
                now_ts=store.clock(),
                token_fn=self.token_fn,
                reader_mode=reader,
            )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            meta.cacheable = True
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
            )

        if kind == "read":
            res = store.read_object(cap, route["obj_type"], route["obj_id"], protocol_version="0.5")
            if res is None:
                return self._render_error(
                    proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, snap, obj = res
            if obj is None:
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    meta=meta,
                    current_state=snap.workspace.version,
                    base_b=base_b,
                    grant=grant,
                    ws_name=snap.workspace.name,
                )
            page = build_object_page(
                base_b=base_b,
                grant=grant,
                snap=snap,
                obj_type=route["obj_type"],
                obj=obj,
                settings=cfg,
                now_ts=store.clock(),
                token_fn=self.token_fn,
                reader_mode=reader,
            )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            meta.cacheable = True
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
            )

        if kind == "receipt":
            res = store.read_receipt_with_ticket(cap, route["nonce"], protocol_version="0.5")
            if res is None:
                return self._render_error(
                    proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            grant, snap, rec, live_ticket, now_ts = res
            if rec is None:
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    meta=meta,
                    current_state=snap.workspace.version,
                    base_b=base_b,
                    grant=grant,
                    ws_name=snap.workspace.name,
                )
            page = build_receipt_page(
                base_b=base_b,
                grant=grant,
                snap=snap,
                rec=rec,
                live_ticket=live_ticket,
                settings=cfg,
                now_ts=now_ts,
                token_fn=self.token_fn,
                reader_mode=reader,
            )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            meta.cacheable = True
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
            )

        if kind == "batch":
            grant = store.authenticate_cap(cap, protocol_version="0.5")
            if grant is None:
                return self._render_error(
                    proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
                )
            if "nbl.batch" not in grant.module_set:
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code="NOT_FOUND",
                    http_status=404,
                    view_mode=view_mode,
                    meta=meta,
                    base_b=base_b,
                    grant=grant,
                )

            reg = grant.allowed_registry()
            comp = compile_program(
                route["program_bytes"],
                reg,
                Limits(
                    max_batch_ops=cfg.max_batch_ops,
                    max_text_bytes=cfg.max_text_bytes,
                    max_program_bytes=cfg.max_url_bytes,
                ),
            )
            if not comp.ok:
                assert comp.diagnostic is not None
                snap_res = store.read_entry_snapshot(cap, protocol_version="0.5", run_application=False)
                cur_state = snap_res[1].workspace.version if snap_res else None
                ws_name = snap_res[1].workspace.name if snap_res else "PCP"
                return self._render_error(
                    proto_ver="0.5",
                    media=media,
                    code=comp.diagnostic.code,
                    http_status=comp.diagnostic.http_status,
                    view_mode=view_mode,
                    meta=meta,
                    slot=comp.diagnostic.slot,
                    current_state=cur_state,
                    message=comp.diagnostic.message,
                    base_b=base_b,
                    grant=grant,
                    ws_name=ws_name,
                )

            assert comp.plan is not None
            outcome = store.execute_batch(
                cap=cap,
                nonce=route["nonce"],
                program_bytes=route["program_bytes"],
                plan=comp.plan,
                protocol_version="0.5",
            )
            page = build_batch_page(
                base_b=base_b,
                grant=grant,
                outcome=outcome,
                settings=cfg,
                now_ts=store.clock(),
                token_fn=self.token_fn,
                reader_mode=reader,
            )
            meta.minted_g_tokens.extend(page.minted_g_tokens)
            if outcome.http_status == 200:
                # Committed writes are never response-cached: §6.2 receipt replay
                # governs duplicates (ALREADY_APPLIED / 409 NONCE_REUSE). Read-only
                # and dry-run batches may be response-cached (state-version guard).
                meta.cacheable = not outcome.receipt_stored
            return self._make_response(
                render_v05_document(page, media=media, view_mode=view_mode),
                status_code=page.http_status,
                media=media,
            )

        return self._render_error(
            proto_ver="0.5", media=media, code="NOT_FOUND", http_status=404, view_mode=view_mode
        )


def create_app(
    settings: Settings | None = None,
    *,
    storage: Storage | None = None,
    token_fn: TokenFn | None = None,
) -> PCPApplication:
    cfg = settings or Settings.from_env()
    store = storage or Storage(
        cfg.db_path,
        confirm_ttl_seconds=cfg.confirm_ttl_seconds,
        lease_seconds=cfg.lease_seconds,
        busy_timeout_ms=cfg.busy_timeout_ms,
    )
    return PCPApplication(cfg, store, token_fn=token_fn)


def get_app() -> PCPApplication:
    app = create_app()
    app.publish_metrics = True
    return app
