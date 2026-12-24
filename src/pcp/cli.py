"""CLI for running the dual-version PCP 0.4 / 0.5 Basic + NBL 0.1 server and managing workspaces & grants."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import uvicorn

from pcp import NBL_VERSION, PCP_VERSION, __version__
from pcp.applications.cli import add_commands
from pcp.applications.cli import inputs as application_inputs
from pcp.cockpit.account import add_admin_commands
from pcp.config import Settings
from pcp.link.cli import add_link_commands
from pcp.lp import DEAD_DROP, DISCOVERY, FEDERATION, SERVICES, validate_profile
from pcp.nbl.compiler import valid_actor_label
from pcp.nbl.registry import (
    ALL_BASIC_V05_MODULES,
    ALL_STANDARD_MODULES,
    PARTIAL_NOTES_V05_MODULES,
    READER_MODULES,
    READER_V05_MODULES,
)
from pcp.nbl.types import Limits
from pcp.policy import EXPECT_POLICIES
from pcp.storage import GrantScope, Storage


def _cmd_cockpit(args: argparse.Namespace) -> int:
    from pcp.cockpit import serve

    return serve(args)


def _cmd_serve(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = Settings.from_env()
    host = args.host or settings.host
    port = args.port or settings.port
    # Disable uvicorn access logs so capability URLs, nonces, and user text are NEVER logged (§63.3).
    uvicorn.run(
        "pcp.app:get_app",
        factory=True,
        host=host,
        port=port,
        access_log=False,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
    return 0


def _cmd_ws_create(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    store = Storage(settings.db_path)
    ws = store.create_workspace(
        slug=args.slug,
        name=args.name,
        project=args.project or "",
        config={"expect_policy": args.expect_policy},
    )
    print(f"Created workspace #{ws.id} slug={ws.slug} name={ws.name!r} version=v{ws.version}")
    return 0


def _cmd_ws_seed(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    store = Storage(settings.db_path)
    if args.variant == "v05":
        ws = store.seed_nordlicht_v05_workspace(slug=args.slug)
    else:
        ws = store.seed_demo_workspace(slug=args.slug)
    print(f"Workspace #{ws.id} slug={ws.slug} project={ws.project!r} version=v{ws.version}")
    return 0


def _cmd_ws_policy(args: argparse.Namespace) -> int:
    store = Storage(Settings.from_env().db_path)
    ws = store.get_workspace_by_slug(args.slug)
    if ws is None:
        print(f"Workspace not found: {args.slug}", file=sys.stderr)
        return 1
    store.set_workspace_config(ws.id, {"expect_policy": args.expect_policy}, merge=True)
    print(f"{ws.slug} expect_policy={args.expect_policy}")
    return 0


def _cmd_ws_list(_args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    store = Storage(settings.db_path)
    workspaces = store.list_workspaces()
    if not workspaces:
        print("No workspaces found.")
        return 0
    print(f"{'ID':<4} {'SLUG':<16} {'VER':<6} {'PROJECT':<16} {'NAME'}")
    for ws in workspaces:
        print(f"{ws.id:<4} {ws.slug:<16} v{ws.version:<5} {ws.project[:15]:<16} {ws.name}")
    return 0


def _build_base_url(settings: Settings, override: str | None, protocol_version: str = "0.4") -> str:
    if override:
        return override.rstrip("/")
    origin = settings.public_base_origin or f"http://localhost:{settings.port}"
    prefix = settings.prefix_for_version(protocol_version)
    return f"{origin.rstrip('/')}{prefix}"


def _cmd_lp_configure(args: argparse.Namespace) -> int:
    store = Storage(Settings.from_env().db_path)
    ws = store.get_workspace_by_slug(args.workspace)
    if not ws:
        print("Workspace not found", file=sys.stderr)
        return 1
    try:
        data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        profile = validate_profile(ws.slug, data)
        store.set_workspace_config(ws.id, {"lp": profile.model_dump()}, merge=True)
    except (OSError, ValueError):
        print(
            "Invalid LP profile. Check the directory, workspace, node, epoch and contact entries.",
            file=sys.stderr,
        )
        return 1
    print(f"LP 0.1 · {ws.slug} · {profile.node} · epoch {profile.epoch} · {len(profile.contacts)} contacts")
    return 0


def _cmd_grant_create(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    store = Storage(settings.db_path)
    ws = store.get_workspace_by_slug(args.workspace)
    if ws is None:
        print(f"Workspace not found: {args.workspace}", file=sys.stderr)
        return 1

    proto = args.pcp_version or ("0.5" if args.agent or args.history or args.programs or args.lp else "0.4")
    scope = GrantScope()

    if args.application == "workspace":
        proto = args.pcp_version or "0.5"
    if args.application and args.application != "workspace":
        if (
            args.pcp_version == "0.4"
            or args.history
            or args.profile == "partial-notes"
            or args.note_ids
            or args.scope_label
        ):
            print("Application grants use PCP 0.5 without workspace history or note scopes.", file=sys.stderr)
            return 1
        proto = "0.5"
        try:
            inputs = application_inputs(args.input)
            modules, scope = store.app_access(
                args.application,
                writable=args.profile == "rw",
                inputs=inputs,
                fields=args.field,
                limits=Limits(settings.max_batch_ops, settings.max_text_bytes, settings.max_url_bytes),
            )
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    elif args.input or args.field:
        print("--input and --field require --application", file=sys.stderr)
        return 1
    elif proto == "0.5":
        if args.profile == "read":
            modules = READER_V05_MODULES
        elif args.profile == "read-batch":
            modules = (
                "core.read",
                "nbl.batch",
                "std.note",
                "std.task",
                "std.memory",
                "std.board",
                "core.next",
            )
        elif args.profile == "partial-notes":
            modules = PARTIAL_NOTES_V05_MODULES
            note_ids = (
                frozenset(int(x.strip()) for x in args.note_ids.split(",") if x.strip())
                if args.note_ids
                else frozenset({1})
            )
            scope = GrantScope(
                scope_label=args.scope_label or "selected notes",
                title_suffix=args.scope_label or "selected notes",
                allowed_note_ids=note_ids,
                partial=True,
            )
        else:
            modules = ALL_BASIC_V05_MODULES
    else:
        if args.profile == "read":
            modules = READER_MODULES
        elif args.profile == "read-batch":
            modules = ("core.read", "nbl.batch", "std.note", "std.task", "std.memory", "std.board")
        elif args.profile == "partial-notes":
            modules = ("core.read", "nbl.batch", "std.note")
            note_ids = (
                frozenset(int(x.strip()) for x in args.note_ids.split(",") if x.strip())
                if args.note_ids
                else frozenset({1})
            )
            scope = GrantScope(
                scope_label=args.scope_label or "selected notes",
                title_suffix=args.scope_label or "selected notes",
                allowed_note_ids=note_ids,
                partial=True,
            )
        else:
            modules = ALL_STANDARD_MODULES

    if args.lp:
        if proto != "0.5" or "lp" not in ws.config:
            print("LP needs PCP 0.5 and a configured workspace. Run pcp lp configure first.", file=sys.stderr)
            return 1
        modules += (DISCOVERY,)
        if args.lp == "federation":
            modules += (FEDERATION,)
        elif args.lp == "dead_drop":
            if scope.app:
                print("LP-03 dead-drop delivery uses the workspace application.", file=sys.stderr)
                return 1
            if "std.board" not in modules:
                modules += ("std.board",)
            modules += (FEDERATION, DEAD_DROP)
        elif args.lp == "services":
            if scope.app:
                print("LP-05 services use the workspace application.", file=sys.stderr)
                return 1
            if "std.note" not in modules:
                modules += ("std.note",)
            modules += (SERVICES,)

    if args.scope_label and scope.scope_label is None:
        scope = GrantScope(scope_label=args.scope_label)

    if args.agent is not None:
        if not valid_actor_label(args.agent):
            print("Invalid agent label (1–64 UTF-8 bytes, letters, digits, spaces, ._@-)", file=sys.stderr)
            return 1
        modules += ("core.attribution",)
    if args.history:
        modules += ("core.history",)
    if args.programs:
        if "nbl.batch" not in modules:
            print("Program registration requires a batch-capable grant.", file=sys.stderr)
            return 1
        modules += ("core.programs",)
    if (args.agent or args.history or args.programs) and proto == "0.4":
        print("Attribution, history and programs require PCP 0.5.", file=sys.stderr)
        return 1
    try:
        cap, rec = store.create_grant(
            ws.id,
            label=args.agent or args.label,
            modules=modules,
            protocol_version=proto,
            scope=scope,
            ttl_seconds=args.ttl,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    base = _build_base_url(settings, args.base_url, protocol_version=proto)
    print(f"Grant ID:      {rec.id}")
    print(f"Protocol:      PCP {rec.protocol_version}")
    print(f"Workspace:     {ws.slug} (#{ws.id})")
    print(f"Label:         {rec.label}")
    if args.application:
        print(f"Application:   {args.application}")
    print(f"Profile:       {args.profile}")
    print(f"Modules:       {' '.join(rec.modules)}")
    print(f"Cap Prefix:    {rec.cap_prefix}...")
    print(f"Entry URL:     {base}/{cap}")
    return 0


def _cmd_grant_list(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    store = Storage(settings.db_path)
    ws_id = None
    if args.workspace:
        ws = store.get_workspace_by_slug(args.workspace)
        if ws is None:
            print(f"Workspace not found: {args.workspace}", file=sys.stderr)
            return 1
        ws_id = ws.id
    grants = store.list_grants(workspace_id=ws_id)
    if not grants:
        print("No grants found.")
        return 0
    print(f"{'ID':<4} {'WS':<4} {'VER':<5} {'PREFIX':<12} {'LABEL':<18} {'STATUS':<9} {'MODULES'}")
    for g in grants:
        status = "REVOKED" if g.revoked else "active" if g.application else "unavailable"
        print(
            f"{g.id:<4} {g.workspace_id:<4} {g.protocol_version:<5} "
            f"{g.cap_prefix + '...':<12} {g.label[:17]:<18} {status:<9} {' '.join(g.modules)}"
        )
    return 0


def _cmd_grant_revoke(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    store = Storage(settings.db_path)
    revoked = store.revoke_grant(args.identifier)
    if revoked is None:
        print(f"Grant not found: {args.identifier}", file=sys.stderr)
        return 1
    print(
        f"Revoked grant #{revoked.id} (PCP {revoked.protocol_version}, {revoked.cap_prefix}..., label={revoked.label})."
    )
    return 0


def _cmd_grant_rotate(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    store = Storage(settings.db_path)
    try:
        rotated = store.rotate_grant(args.identifier)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if rotated is None:
        print(f"Grant not found: {args.identifier}", file=sys.stderr)
        return 1
    cap, rec = rotated
    base = _build_base_url(settings, args.base_url, protocol_version=rec.protocol_version)
    print(f"Rotated -> Grant #{rec.id} (PCP {rec.protocol_version}, {rec.cap_prefix}..., label={rec.label})")
    print(f"New Entry URL: {base}/{cap}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pcp", description="PCP 0.4 / 0.5 Basic + NBL 0.1 Server & Grant CLI"
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"pcp-server {__version__} (PCP {PCP_VERSION}, NBL {NBL_VERSION})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add_commands(sub)
    add_link_commands(sub)
    add_admin_commands(sub)

    cockpit = sub.add_parser("cockpit", help="Run the local PCP cockpit with an optional Demo Workspace")
    cockpit.add_argument("--port", type=int, default=8766)
    cockpit.add_argument("--demo", action="store_true", help="Use a disposable Nordlicht workspace")
    cockpit.set_defaults(func=_cmd_cockpit)

    p_serve = sub.add_parser("serve", help="Run the dual-version PCP HTTP server")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.set_defaults(func=_cmd_serve)

    p_ws = sub.add_parser("workspace", help="Manage workspaces")
    ws_sub = p_ws.add_subparsers(dest="ws_command", required=True)

    p_wsc = ws_sub.add_parser("create", help="Create a new empty workspace")
    p_wsc.add_argument("--slug", required=True)
    p_wsc.add_argument("--name", required=True)
    p_wsc.add_argument("--project", default="")
    p_wsc.add_argument("--expect-policy", choices=EXPECT_POLICIES, default="off")
    p_wsc.set_defaults(func=_cmd_ws_create)

    p_wss = ws_sub.add_parser("seed", help="Seed a synthetic Nordlicht workspace")
    p_wss.add_argument("--slug", default="demo")
    p_wss.add_argument("--variant", choices=("v04", "v05"), default="v04")
    p_wss.set_defaults(func=_cmd_ws_seed)

    p_wsp = ws_sub.add_parser("policy", help="Update the workspace version precondition")
    p_wsp.add_argument("--slug", required=True)
    p_wsp.add_argument("--expect-policy", choices=EXPECT_POLICIES, required=True)
    p_wsp.set_defaults(func=_cmd_ws_policy)

    p_wsl = ws_sub.add_parser("list", help="List workspaces")
    p_wsl.set_defaults(func=_cmd_ws_list)

    lp = sub.add_parser("lp", help="Configure local LP node identity and trusted contacts")
    configure = lp.add_subparsers(dest="lp_command", required=True).add_parser("configure")
    configure.add_argument("--workspace", required=True)
    configure.add_argument("--file", required=True, help="Local JSON profile")
    configure.set_defaults(func=_cmd_lp_configure)

    p_gr = sub.add_parser("grant", help="Manage capability grants")
    gr_sub = p_gr.add_subparsers(dest="grant_command", required=True)

    p_grc = gr_sub.add_parser("create", help="Create a capability grant")
    p_grc.add_argument("--workspace", default="demo")
    p_grc.add_argument("--application", help="Installed PCP application ID")
    p_grc.add_argument("--input", action="append", default=[], metavar="NAME=VALUE", help="Landing input")
    p_grc.add_argument("--field", action="append", help="Include this field of the landing operation")
    labels = p_grc.add_mutually_exclusive_group()
    labels.add_argument("--label", default="default", help="Private operator label")
    labels.add_argument("--agent", help="Public grant label recorded on new receipts")
    p_grc.add_argument(
        "--lp",
        choices=("discovery", "federation", "dead_drop", "services"),
        help="Enable LP discovery, federation reads, dead-drop delivery or local services",
    )
    p_grc.add_argument("--history", action="store_true", help="Allow scoped workspace change history")
    p_grc.add_argument("--programs", action="store_true", help="Allow the short program registry")
    p_grc.add_argument("--pcp-version", choices=("0.4", "0.5"))
    p_grc.add_argument("--profile", choices=("rw", "read", "read-batch", "partial-notes"), default="rw")
    p_grc.add_argument("--note-ids", default=None, help="Comma-separated allowed note IDs for partial-notes")
    p_grc.add_argument("--scope-label", default=None, help="Optional scope label for grant")
    p_grc.add_argument("--ttl", type=int, default=None, help="Optional grant lifetime in seconds")
    p_grc.add_argument("--base-url", default=None)
    p_grc.set_defaults(func=_cmd_grant_create)

    p_grl = gr_sub.add_parser("list", help="List grants (never prints full capabilities)")
    p_grl.add_argument("--workspace", default=None)
    p_grl.set_defaults(func=_cmd_grant_list)

    p_grr = gr_sub.add_parser("revoke", help="Instantly revoke a grant by ID or prefix")
    p_grr.add_argument("identifier")
    p_grr.set_defaults(func=_cmd_grant_revoke)

    p_grrot = gr_sub.add_parser("rotate", help="Revoke and replace a grant")
    p_grrot.add_argument("identifier")
    p_grrot.add_argument("--base-url", default=None)
    p_grrot.set_defaults(func=_cmd_grant_rotate)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
