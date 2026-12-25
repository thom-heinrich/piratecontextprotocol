"""PCP 0.5 Basic projection layer and deterministic action compiler (§§10–18)."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Callable
from urllib.parse import urlsplit

from pcp.config import Settings
from pcp.handover import encode_handover_path, generate_handover_token
from pcp.history import HistoryEntry
from pcp.identifiers import generate_nonce, is_valid_nonce
from pcp.nbl.compiler import compile_program
from pcp.nbl.registry import Registry
from pcp.nbl.types import Limits, LiteralRef, Plan, SlotRef, SlotResult
from pcp.policy import extra_stage
from pcp.programs import ProgramView
from pcp.storage import (
    BatchExecutionOutcome,
    GrantRecord,
    ReceiptRecord,
    TicketRecord,
    WorkspaceRecord,
    WorkspaceSnapshot,
    epoch_to_iso,
)

ACTION_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,47}$")
TokenFn = Callable[[], str]


@dataclass(frozen=True)
class ActionCandidate:
    """Internal pre-binding candidate (§12.1)."""

    key: str
    caption: str
    role: str  # READ | PREVIEW | WRITE
    route: str | None = None
    program: str | None = None
    seeded: bool = True
    priority: int = 3  # 0 recovery, 1 result, 2 context, 3 navigation
    rule_order: int = 100
    tie_id: int = 0
    required: bool = False
    is_pagination: bool = False
    target_ref: str | None = None
    source_slot: int | None = None


@dataclass(frozen=True)
class BoundAction:
    """Concrete validated, bound action ready for Operator (variant C) or Reader (opaque op=) rendering."""

    key: str
    caption: str
    role: str  # READ | PREVIEW | WRITE
    url: str
    path: str
    is_pagination: bool = False
    op_token: str = ""
    handover_token: str | None = None
    handover_url: str | None = None


@dataclass(frozen=True)
class ProjectedPage:
    """Immutable authorized PCP 0.5 Basic view passed to HTML/Markdown serializers (§10.1)."""

    title: str
    http_status: int
    version: int | None
    utc: str
    coverage: str  # COMPLETE | PARTIAL
    scope: str
    modules: tuple[str, ...]
    limits_line: str
    rows: tuple[str, ...]
    next_actions: tuple[BoundAction, ...]
    more_actions: tuple[BoundAction, ...]
    command_signatures: tuple[str, ...] = ()
    show_commands: bool = False
    nonce_suggestions: tuple[str, ...] = ()
    minted_g_tokens: tuple[str, ...] = ()

    def evidence_lines(self) -> tuple[str, ...]:
        """Only a new logical row can start a record. Preserve blank lines in data."""
        return tuple(continuations(row) for row in self.rows)


def continuations(text: str) -> str:
    return re.sub(r"\r\n|[\n\r\x85\u2028\u2029]", "\n│ ", text)


# ── Pure Scoped Helpers (§11.1) ─────────────────────────────────────────


def _attribution(record: ReceiptRecord | BatchExecutionOutcome) -> list[str]:
    rows = []
    if record.grant_label:
        rows.append(f"GRANT_LABEL: {record.grant_label}")
    if record.claimed_by:
        rows.append(f"CLAIMED_BY: {record.claimed_by} (unverified)")
    return rows


def _format_limits_line(
    settings: Settings,
    ws: WorkspaceRecord | None = None,
    grant: GrantRecord | None = None,
) -> str:
    modules = grant.module_set if grant else set()
    extended = modules.intersection({"core.history", "core.attribution", "core.programs"})
    return (
        f"max_url_bytes={settings.max_url_bytes} "
        f"max_batch_ops={settings.max_batch_ops} "
        f"max_text_bytes={settings.max_text_bytes} "
        f"confirm_ttl={settings.confirm_ttl_seconds}"
        + (f" expect_policy={ws.expect_policy}" if ws and (extended or "expect_policy" in ws.config) else "")
        + (
            f" program_ttl={settings.program_ttl_seconds} max_registered_bytes={settings.max_registered_bytes}"
            if "core.programs" in modules
            else ""
        )
        + (f" lease_seconds={settings.lease_seconds}" if "lp.tasks" in modules else "")
    )


def _format_slot_line_v05(sr: SlotResult) -> str:
    if sr.op == "note/search" and sr.status == "OK":
        ids = sr.target if sr.target else "none"
        ids_space = " ".join(ids.split(",")) if ids != "none" else "none"
        more = sr.meta.get("more", "false")
        return f"@{sr.slot} OK | note/search | CODE: {sr.code} | IDS: {ids_space} | MORE: {more}"
    if sr.op == "note/stage_delete" and sr.status == "OK":
        obj = sr.meta.get("target", sr.target)
        return f"@{sr.slot} OK | note/stage_delete | OBJECT: {obj} | CODE: {sr.code}"
    parts = [f"@{sr.slot} {sr.status}", sr.op]
    if sr.target:
        parts.append(sr.target)
    if sr.code:
        parts.append(sr.code)
    for k, v in sr.meta.items():
        parts.append(f"{k}={v}")
    return " | ".join(parts)


# ── Action Compiler Pipeline (§12 & §13) ────────────────────────────────


class _TokenAllocator:
    """Per-page collision-free 16-char seed/nonce allocator (§13.2)."""

    def __init__(
        self,
        *,
        token_fn: TokenFn | None = None,
        forbidden: set[str] | None = None,
    ) -> None:
        self._fn = token_fn or generate_nonce
        self._custom = token_fn is not None
        self._used: set[str] = set(forbidden or ())

    def next_token(self) -> str:
        attempts = 1 if self._custom else 64
        for _ in range(attempts):
            val = self._fn()
            if not is_valid_nonce(val):
                raise ValueError(f"Token generator produced invalid 16-char identifier: {val!r}")
            if val not in self._used:
                self._used.add(val)
                return val
        raise ValueError("Token collision or exhausted deterministic token source")


def _canonical_plan_key(plan: Plan, role: str) -> tuple[Any, ...]:
    opts_key = (
        plan.opts.expect_version,
        plan.opts.dry_run,
        plan.opts.lenient,
        plan.opts.view_receipt,
        plan.opts.claimed_by,
    )
    ops_key = tuple(
        (
            op.op,
            tuple(("slot", a.slot) if isinstance(a, SlotRef) else a for a in op.args),
            tuple(
                (
                    k,
                    ("slot", v.slot)
                    if isinstance(v, SlotRef)
                    else (("ref", v.obj_type, v.obj_id) if isinstance(v, LiteralRef) else v),
                )
                for k, v in sorted(op.kwargs.items())
            ),
        )
        for op in plan.ops
    )
    return ("plan", role, opts_key, ops_key)


def _validate_candidate(
    cand: ActionCandidate,
    *,
    allowed_reg: Registry,
    limits: Limits,
) -> tuple[str, tuple[Any, ...]] | None:
    """Validate candidate syntax, allowlist, and real NBL §20 parser rules (§12.2, M10).

    Returns `(actual_role, semantic_key)` or `None` if candidate is UNAVAILABLE.
    """
    if not ACTION_KEY_RE.fullmatch(cand.key) or not cand.caption.strip():
        return None

    if cand.program is not None:
        if cand.route is not None:
            return None
        try:
            prog_bytes = cand.program.encode("ascii")
        except UnicodeEncodeError:
            return None
        comp = compile_program(prog_bytes, allowed_reg, limits)
        if not comp.ok or comp.plan is None or extra_stage(comp.plan) is not None:
            # Drop the entire candidate as a unit if any operation is disabled/invalid (M10).
            return None
        actual_role = (
            "PREVIEW" if comp.plan.opts.dry_run else ("READ" if not comp.plan.is_mutating else "WRITE")
        )
        if actual_role != cand.role:
            return None
        return actual_role, _canonical_plan_key(comp.plan, actual_role)

    if cand.route is not None:
        if cand.route.startswith("/p/") and not cand.seeded and cand.role != "READ":
            if not re.fullmatch(r"/p/[A-Za-z0-9_-]{12}/(run|seal|revoke)", cand.route):
                return None
            if cand.role not in {"WRITE", "PREVIEW"} or (
                not cand.route.endswith("/run") and cand.role != "WRITE"
            ):
                return None
            return cand.role, ("program", cand.route)
        if cand.role != "READ":
            return None
        # Distinguish REFRESH vs ENTRY even if both read "" only when keys differ intentionally;
        # otherwise coalesce identical route intents before minting randomness (M11).
        sem_key: tuple[Any, ...] = ("route", cand.route)
        return "READ", sem_key

    return None


def _split_base_url(base_b: str) -> tuple[str, str]:
    parsed = urlsplit(base_b)
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    return origin, parsed.path


def compile_and_bind_actions(
    candidates: list[ActionCandidate],
    *,
    base_b: str,
    grant: GrantRecord,
    settings: Settings,
    shortlist_k: int | None = None,
    token_fn: TokenFn | None = None,
    forbidden_tokens: set[str] | None = None,
    include_nonces: bool = False,
    reader_mode: bool = False,
) -> tuple[tuple[BoundAction, ...], tuple[BoundAction, ...], tuple[str, ...]]:
    """Run the §13.1 pipeline: filter -> coalesce -> sort -> bind -> measure -> slice NEXT/MORE."""
    if "lp.discovery" in grant.module_set:
        candidates = [
            *candidates,
            ActionCandidate(
                "LP_NODE", "Node and services", "READ", route="/lp/node", priority=3, rule_order=80
            ),
        ]
        if "lp.services" in grant.module_set:
            candidates.append(
                ActionCandidate(
                    "LP_SERVICES",
                    "List job services",
                    "READ",
                    route="/lp/services",
                    priority=2,
                    rule_order=-2,
                )
            )
        if "lp.federation" in grant.module_set and not any(c.key.startswith("RESOLVE_") for c in candidates):
            candidates.append(
                ActionCandidate(
                    "LP_DIRECTORY",
                    "Discover services",
                    "READ",
                    route="/lp/directory",
                    priority=2,
                    rule_order=-1,
                )
            )
    k = shortlist_k if shortlist_k is not None else settings.max_next_actions
    allowed_reg = grant.allowed_registry()
    limits = Limits(
        max_batch_ops=settings.max_batch_ops,
        max_text_bytes=settings.max_text_bytes,
        max_program_bytes=settings.max_url_bytes,
    )
    url_budget = settings.effective_control_url_budget
    origin, base_path = _split_base_url(base_b)
    emit_handover = (
        (not reader_mode) and settings.handover_links and base_path.startswith("/pcp/") and bool(origin)
    )

    # 1. Validate & filter against grant allowlist + real NBL §20 parser; collect semantic keys
    validated: list[tuple[ActionCandidate, tuple[Any, ...]]] = []
    for cand in candidates:
        res = _validate_candidate(cand, allowed_reg=allowed_reg, limits=limits)
        if res is None:
            continue
        _role, sem_key = res
        validated.append((cand, sem_key))

    # 2. Deterministic sort BEFORE deduplication so the highest-priority / explicit-rule
    #    candidate wins when two candidates express the same semantic intent (§13.1, M11).
    validated.sort(key=lambda pair: (pair[0].priority, pair[0].rule_order, -pair[0].tie_id, pair[0].key))

    # 3. Coalesce semantic duplicates & unique keys BEFORE minting randomness (M11)
    deduped: list[ActionCandidate] = []
    seen_sem: set[tuple[Any, ...]] = set()
    seen_keys: set[str] = set()
    for cand, sem_key in validated:
        if cand.key in seen_keys:
            continue
        if sem_key in seen_sem:
            continue
        seen_keys.add(cand.key)
        seen_sem.add(sem_key)
        deduped.append(cand)

    # 4. Separate primary NEXT pool (top k eligible non-overflow items) vs MORE items
    alloc = _TokenAllocator(token_fn=token_fn, forbidden=forbidden_tokens)
    minted_g_seen: set[str] = set()
    bound_all: list[tuple[ActionCandidate, BoundAction]] = []

    for cand in deduped:
        if cand.program is not None:
            nonce = alloc.next_token()
            path = f"/n/{nonce}/b/{cand.program}"
        elif cand.seeded:
            seed = alloc.next_token()
            sub = cand.route or ""
            path = f"/s/{seed}{sub}"
        else:
            path = cand.route or ""

        full_url = f"{base_b}{path}"
        if not full_url.isascii() or len(full_url.encode("ascii")) > url_budget:
            # §17.2 & M21: omit optional controls exceeding budget without truncating!
            if not cand.required:
                continue
            # Even for required controls, never emit > hard max_url_bytes
            if len(full_url.encode("ascii")) > settings.max_url_bytes:
                continue

        full_path = f"{base_path}{path}"
        op_token = encode_handover_path(full_path)
        h_tok: str | None = None
        h_url: str | None = None
        if emit_handover:
            h_tok = generate_handover_token()
            while h_tok in minted_g_seen:
                h_tok = generate_handover_token()
            minted_g_seen.add(h_tok)
            h_url = f"{origin}/g/{h_tok}/{op_token}"
            if len(h_url) > url_budget:
                h_tok = h_url = None

        bound_all.append(
            (
                cand,
                BoundAction(
                    key=cand.key,
                    caption=cand.caption,
                    role=cand.role,
                    url=full_url,
                    path=path,
                    is_pagination=cand.is_pagination,
                    op_token=op_token,
                    handover_token=h_tok,
                    handover_url=h_url,
                ),
            )
        )

    # Slice NEXT (up to k items with priority <= 2)
    next_list: list[BoundAction] = []
    more_list: list[BoundAction] = []
    for cand, ba in bound_all:
        if len(next_list) < k and cand.priority <= 2:
            next_list.append(ba)
        else:
            more_list.append(ba)

    # Suggested nonces (3 fresh, distinct from all bound tokens and receipt nonce)
    nonces: list[str] = []
    if include_nonces and grant.is_writable:
        for _ in range(3):
            nonces.append(alloc.next_token())

    return tuple(next_list), tuple(more_list), tuple(nonces)


def _collect_minted_tokens(
    next_actions: tuple[BoundAction, ...],
    more_actions: tuple[BoundAction, ...],
) -> tuple[str, ...]:
    return tuple(a.handover_token for a in (*next_actions, *more_actions) if a.handover_token)


# ── Configured Presets Helper (§14) ─────────────────────────────────────


def _command_signatures(grant: GrantRecord) -> tuple[str, ...]:
    reg = grant.allowed_registry()
    return tuple(spec.signature_v05 for spec in reg.all_specs())


# ── View Projectors (§15 & §16) ─────────────────────────────────────────


def receipt_rows(rec: ReceiptRecord, ws: WorkspaceRecord) -> list[str]:
    rows = [
        f"RESULT: {rec.result} | CODE: {rec.code} | MODE: {rec.mode} | OPS: {rec.ok_count}/{rec.total_count}",
        f"EXECUTED_STATE: v{rec.executed_state} | CURRENT_STATE: v{ws.version} | AT: {rec.at_utc}",
    ]
    rows.extend(_attribution(rec))
    rows.extend(_format_slot_line_v05(sr) for sr in rec.slots)
    return rows


def batch_rows(outcome: BatchExecutionOutcome, ws: WorkspaceRecord) -> list[str]:
    hdr_parts = [f"RESULT: {outcome.result}", f"CODE: {outcome.code}"]
    if outcome.original_code:
        hdr_parts.append(f"ORIGINAL_CODE: {outcome.original_code}")
    if outcome.mode:
        hdr_parts.append(f"MODE: {outcome.mode}")
    hdr_parts.append(f"OPS: {outcome.ok_count}/{outcome.total_count}")

    if outcome.receipt_stored and outcome.executed_state is not None:
        rows = [
            " | ".join(hdr_parts),
            f"EXECUTED_STATE: v{outcome.executed_state} | CURRENT_STATE: v{ws.version} | AT: {outcome.at_utc}",
        ]
    else:
        hdr_parts.append(f"CURRENT_STATE: v{ws.version}")
        rows = [" | ".join(hdr_parts)]

    rows.extend(_attribution(outcome))
    rows.extend(_format_slot_line_v05(sr) for sr in outcome.slots)
    return rows


def error_rows(outcome: BatchExecutionOutcome, cur_state: int | None) -> list[str]:
    snap = outcome.snapshot
    parts = ["RESULT: ERROR", f"CODE: {outcome.code}"]
    if outcome.error_slot is not None:
        parts.append(f"SLOT: {outcome.error_slot}")
    if outcome.expected_version is not None:
        parts.append(f"EXPECTED: v{outcome.expected_version}")
    if cur_state is not None:
        parts.append(f"CURRENT_STATE: v{cur_state}")
    rows = [" | ".join(parts)]

    if outcome.expect_required_by and snap:
        rows.append(
            f"EXPECT_POLICY: {snap.workspace.expect_policy} | REQUIRED_BY: {outcome.expect_required_by}"
        )

    # Include slot breakdown for multi-slot atomic rollback or lenient all-failed batches (NEVER disclose ticket ID on TICKET_EXPIRED!)
    if outcome.slots and len(outcome.slots) > 1:
        for sr in outcome.slots:
            rows.append(_format_slot_line_v05(sr))

    return rows


def build_entry_page(
    *,
    base_b: str,
    grant: GrantRecord,
    snap: WorkspaceSnapshot,
    settings: Settings,
    now_ts: float,
    token_fn: TokenFn | None = None,
    reader_mode: bool = False,
) -> ProjectedPage:
    page = grant.application.pages.build_entry_page(
        base_b=base_b,
        grant=grant,
        snap=snap,
        settings=settings,
        now_ts=now_ts,
        token_fn=token_fn,
        reader_mode=reader_mode,
    )
    if "lp.discovery" in grant.module_set:
        from pcp.lp import directory_for

        record = directory_for(snap.workspace, grant, now_ts).local
        page = replace(page, rows=("LP_RECORD: " + record.model_dump_json(), *page.rows))
    return page


def build_help_page(
    *,
    base_b: str,
    grant: GrantRecord,
    snap: WorkspaceSnapshot,
    settings: Settings,
    now_ts: float,
    token_fn: TokenFn | None = None,
    reader_mode: bool = False,
) -> ProjectedPage:
    page = grant.application.pages.build_help_page(
        base_b=base_b,
        grant=grant,
        snap=snap,
        settings=settings,
        now_ts=now_ts,
        token_fn=token_fn,
        reader_mode=reader_mode,
    )
    if "lp.discovery" in grant.module_set:
        extra = ["LP 0.1: /lp/node (identity and declared services)"]
        if "lp.services" in grant.module_set:
            extra.append("LP-05: /lp/services | /lp/job/{id} (submitting grant only)")
            if grant.allowed_registry().get("job/submit"):
                extra.append(
                    "job/submit accepts a service key and a visible note ID. ACCEPTED means queued. Read the job for its outcome."
                )
        if "lp.federation" in grant.module_set:
            extra.append("LP: /lp/directory | /lp/resolve/{workspace} | /lp/resolve/{workspace}:note.17")
        page = replace(page, rows=(*extra, *page.rows))
    return page


def build_list_page(
    *,
    base_b: str,
    grant: GrantRecord,
    ws: WorkspaceRecord,
    collection: str,
    items: list[Any],
    next_before_id: int | None,
    settings: Settings,
    now_ts: float,
    token_fn: TokenFn | None = None,
    reader_mode: bool = False,
) -> ProjectedPage:
    return grant.application.pages.build_list_page(
        base_b=base_b,
        grant=grant,
        ws=ws,
        collection=collection,
        items=items,
        next_before_id=next_before_id,
        settings=settings,
        now_ts=now_ts,
        token_fn=token_fn,
        reader_mode=reader_mode,
    )


def build_object_page(
    *,
    base_b: str,
    grant: GrantRecord,
    snap: WorkspaceSnapshot,
    obj_type: str,
    obj: Any,
    settings: Settings,
    now_ts: float,
    token_fn: TokenFn | None = None,
    reader_mode: bool = False,
) -> ProjectedPage:
    return grant.application.pages.build_object_page(
        base_b=base_b,
        grant=grant,
        snap=snap,
        obj_type=obj_type,
        obj=obj,
        settings=settings,
        now_ts=now_ts,
        token_fn=token_fn,
        reader_mode=reader_mode,
    )


def build_receipt_page(
    *,
    base_b: str,
    grant: GrantRecord,
    snap: WorkspaceSnapshot,
    rec: ReceiptRecord,
    live_ticket: TicketRecord | None,
    settings: Settings,
    now_ts: float,
    token_fn: TokenFn | None = None,
    reader_mode: bool = False,
) -> ProjectedPage:
    return grant.application.pages.build_receipt_page(
        base_b=base_b,
        grant=grant,
        snap=snap,
        rec=rec,
        live_ticket=live_ticket,
        settings=settings,
        now_ts=now_ts,
        token_fn=token_fn,
        reader_mode=reader_mode,
    )


def build_batch_page(
    *,
    base_b: str,
    grant: GrantRecord,
    outcome: BatchExecutionOutcome,
    settings: Settings,
    now_ts: float,
    token_fn: TokenFn | None = None,
    reader_mode: bool = False,
) -> ProjectedPage:
    return grant.application.pages.build_batch_page(
        base_b=base_b,
        grant=grant,
        outcome=outcome,
        settings=settings,
        now_ts=now_ts,
        token_fn=token_fn,
        reader_mode=reader_mode,
    )


def build_diagnostic_page(
    *,
    code: str,
    http_status: int,
    settings: Settings,
    now_ts: float,
    slot: int | None = None,
    current_state: int | None = None,
    expected_version: int | None = None,
    message: str = "",
    base_b: str | None = None,
    grant: GrantRecord | None = None,
    ws_name: str = "PCP",
    token_fn: TokenFn | None = None,
    reader_mode: bool = False,
) -> ProjectedPage:
    """Render a PCP 0.5 diagnostic page (never discloses private fields when grant is absent!)."""
    now_utc = epoch_to_iso(now_ts)
    parts = ["RESULT: ERROR", f"CODE: {code}"]
    if slot is not None:
        parts.append(f"SLOT: {slot}")
    if expected_version is not None:
        parts.append(f"EXPECTED: v{expected_version}")
    if current_state is not None:
        parts.append(f"CURRENT_STATE: v{current_state}")
    rows = [" | ".join(parts)]
    if message:
        rows.append(message)

    next_actions: tuple[BoundAction, ...] = ()
    more_actions: tuple[BoundAction, ...] = ()
    modules: tuple[str, ...] = grant.modules if grant is not None else ()

    if grant and grant.scope.app:
        ws_name = grant.application.name
    if base_b and grant is not None:
        cands = [
            ActionCandidate(
                key="REFRESH",
                caption=grant.application.name if grant.scope.app else "Refresh workspace",
                role="READ",
                route="",
                seeded=True,
                priority=0,
                rule_order=0,
                required=True,
            ),
            ActionCandidate(
                key="HELP",
                caption="Read command reference",
                role="READ",
                route="/help",
                seeded=False,
                priority=3,
                rule_order=10,
                required=True,
            ),
        ]
        next_actions, more_actions, _ = compile_and_bind_actions(
            cands,
            base_b=base_b,
            grant=grant,
            settings=settings,
            token_fn=token_fn,
            include_nonces=False,
            reader_mode=reader_mode,
        )

    return ProjectedPage(
        title=f"{ws_name} / error {code}" if grant is not None else f"Error {code}",
        http_status=http_status,
        version=current_state,
        utc=now_utc,
        coverage="COMPLETE",
        scope="error",
        modules=modules,
        limits_line=_format_limits_line(settings),
        rows=tuple(rows),
        next_actions=next_actions,
        more_actions=more_actions,
        show_commands=False,
        nonce_suggestions=(),
        minted_g_tokens=_collect_minted_tokens(next_actions, more_actions),
    )


def build_extension_page(
    *,
    title: str,
    scope: str,
    grant: GrantRecord,
    ws: WorkspaceRecord,
    rows: list[str],
    candidates: list[ActionCandidate],
    base_b: str,
    settings: Settings,
    now_ts: float,
    token_fn: TokenFn | None,
    reader_mode: bool,
    partial: bool = False,
) -> ProjectedPage:
    candidates.extend(
        [
            ActionCandidate(
                "ENTRY",
                grant.application.name if grant.scope.app else "Workspace",
                "READ",
                route="",
                required=True,
            ),
            ActionCandidate(
                "HELP", "Read command reference", "READ", route="/help", seeded=False, required=True
            ),
        ]
    )
    primary, more, _ = compile_and_bind_actions(
        candidates,
        base_b=base_b,
        grant=grant,
        settings=settings,
        token_fn=token_fn,
        reader_mode=reader_mode,
    )
    return ProjectedPage(
        title=f"{grant.application.name if grant.scope.app else ws.name} / {title}",
        http_status=200,
        version=ws.version,
        utc=epoch_to_iso(now_ts),
        coverage="PARTIAL" if partial or grant.scope.is_restricted else "COMPLETE",
        scope=scope,
        modules=grant.modules,
        limits_line=_format_limits_line(settings, ws, grant),
        rows=tuple(rows),
        next_actions=primary,
        more_actions=more,
        minted_g_tokens=_collect_minted_tokens(primary, more),
    )


def build_history_page(
    *,
    entries: list[HistoryEntry],
    before: int | None,
    next_before: int | None,
    **kwargs: Any,
) -> ProjectedPage:
    rows = [f"COUNT: {len(entries)} | MORE: {str(next_before is not None).lower()}"]
    for entry in entries:
        claim = f" | CLAIMED_BY: {entry.claimed_by} (unverified)" if entry.claimed_by else ""
        rows.append(
            f"AT: {entry.at} | GRANT_LABEL: {entry.grant_label or '(unlabelled)'}{claim}"
            f" | OPS: {', '.join(entry.operations)} | STATE: v{entry.state}"
        )
    suffix = f"/before/{before}" if before is not None else ""
    choices = [
        ActionCandidate("REFRESH", "Refresh history", "READ", route=f"/history{suffix}", required=True)
    ]
    if next_before is not None:
        choices.append(
            ActionCandidate(
                "OLDER",
                "Earlier changes",
                "READ",
                route=f"/history/before/{next_before}",
                priority=1,
                is_pagination=True,
                required=True,
            )
        )
    return build_extension_page(
        title="change history",
        scope="history",
        rows=rows,
        candidates=choices,
        partial=next_before is not None,
        **kwargs,
    )


def build_program_page(
    *,
    view: ProgramView,
    grant: GrantRecord,
    base_b: str,
    settings: Settings,
    now_ts: float,
    token_fn: TokenFn | None,
    reader_mode: bool,
) -> ProjectedPage:
    ws = view.workspace
    path = f"/p/{view.short}"
    rows = [
        f"PROGRAM: {view.short} | STATUS: {view.status} | BYTES: {view.size}",
        f"EXPIRES_AT: {epoch_to_iso(view.expires_at)} | EXECUTION_NONCE: {view.run_nonce}",
        f"EXPECT_POLICY: {ws.expect_policy}",
    ]
    choices: list[ActionCandidate] = []
    if view.status != "REVOKED":
        choices.append(
            ActionCandidate(
                "PREVIEW",
                "Inspect saved program",
                "READ",
                route=path,
                seeded=False,
                priority=1,
                required=True,
            )
        )
        choices.append(ActionCandidate("REFRESH", "Refresh registration", "READ", route=path + "/preview"))
    if view.status == "DRAFT":
        rows.append(f"CHUNKS: {view.chunks} | NEXT_PART: {view.chunks + 1}")
        if view.chunks:
            choices.append(
                ActionCandidate(
                    "SEAL",
                    "Validate and freeze program",
                    "WRITE",
                    route=path + "/seal",
                    seeded=False,
                    priority=2,
                )
            )
    if view.plan:
        plan = view.plan
        effect = "PREVIEW" if plan.opts.dry_run else ("WRITE" if plan.is_mutating else "READ")
        expected = f"v{plan.opts.expect_version}" if plan.opts.expect_version is not None else "none"
        rows.append(f"MODE: {plan.mode} | EFFECT: {effect} | EXPECT: {expected} | OPS: {len(plan.ops)}")
        if plan.opts.claimed_by:
            rows.append(f"CLAIMED_BY: {plan.opts.claimed_by} (unverified)")
        if view.guard:
            rows.append(f"EXPECT_REQUIRED_BY: {view.guard}")
        for op in plan.ops:

            def display(arg: Any) -> str:
                if isinstance(arg, SlotRef):
                    return f"@{arg.slot}"
                if isinstance(arg, LiteralRef):
                    return arg.format()
                return repr(arg)

            args = [display(arg) for arg in op.args]
            args.extend(f"{k}={display(v)}" for k, v in op.kwargs.items())
            rows.append(f"PLAN @{op.slot} | {op.op}({', '.join(args)}) | {op.access.upper()}")
        if view.status == "EXECUTED":
            choices.append(
                ActionCandidate(
                    "RECEIPT",
                    "Retrieve committed result",
                    "READ",
                    route=f"/receipt/{view.run_nonce}",
                    priority=1,
                    required=True,
                )
            )
        elif effect == "WRITE" and view.guard and plan.opts.expect_version is None:
            rows.append("BLOCKED: EXPECT_REQUIRED. Register a new program with a version guard.")
        elif plan.opts.expect_version is not None and plan.opts.expect_version != ws.version:
            rows.append(
                "BLOCKED: VERSION_CONFLICT. Inspect the current workspace before registering a new program."
            )
        else:
            choices.append(
                ActionCandidate(
                    "RUN",
                    "Run saved program",
                    effect,
                    route=path + "/run",
                    seeded=False,
                    priority=2,
                    required=True,
                )
            )
            if effect == "WRITE":
                rows.append("Opening the RUN address may commit the change.")
    if view.status in {"DRAFT", "SEALED"}:
        choices.append(
            ActionCandidate(
                "REVOKE",
                "Revoke saved program",
                "WRITE",
                route=path + "/revoke",
                seeded=False,
                priority=2,
            )
        )
    return build_extension_page(
        title="saved program",
        scope="program",
        grant=grant,
        ws=ws,
        rows=rows,
        candidates=choices,
        base_b=base_b,
        settings=settings,
        now_ts=now_ts,
        token_fn=token_fn,
        reader_mode=reader_mode,
    )
