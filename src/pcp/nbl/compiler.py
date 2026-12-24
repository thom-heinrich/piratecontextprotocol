"""Standalone NBL 0.1 byte-level EBNF compiler and static validator (§§9–11)."""

from __future__ import annotations

import datetime
import re
from typing import Any

from pcp.identifiers import is_valid_ticket
from pcp.nbl.registry import Registry
from pcp.nbl.types import (
    MAX_INT64,
    CompileResult,
    Diagnostic,
    Limits,
    LiteralRef,
    Operation,
    Plan,
    PlanOptions,
    SlotRef,
)

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
VERSION_RE = re.compile(r"^(0|[1-9][0-9]{0,18})$")
POSITIVE_INT_RE = re.compile(r"^[1-9][0-9]{0,18}$")
DUE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
LITERAL_REF_RE = re.compile(r"^(note|task|dd)\.([1-9][0-9]{0,18})$")
RAW_SEGMENT_ALLOWED_BYTES = frozenset(
    b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._~@=:-%"
)
HEX_BYTES = frozenset(b"0123456789ABCDEFabcdef")
RESERVED_VALUES = frozenset((".", "..", "--"))
REFERENCABLE_TYPES = frozenset(("note", "task", "dd"))
VALID_PRIOS = frozenset(("low", "normal", "high"))
EXTERNAL_RESERVED_GROUPS = frozenset(("mcp", "exit"))
TICKET_ISOLATED_OPS = frozenset(("ticket/confirm", "ticket/cancel"))


def valid_actor_label(value: str) -> bool:
    """Single-line display metadata, never a trusted instruction or credential."""
    return (
        1 <= len(value.encode("utf-8")) <= 64
        and value == value.strip()
        and value.isprintable()
        and all(c.isalnum() or c in " ._@-" for c in value)
    )


def _err(code: str, http_status: int, slot: int | None = None, message: str = "") -> CompileResult:
    return CompileResult(
        diagnostic=Diagnostic(code=code, http_status=http_status, slot=slot, message=message)
    )


def _strict_percent_decode(raw_seg: bytes, *, slot: int | None) -> tuple[str | None, Diagnostic | None]:
    """Validate raw segment grammar and perform strict single-pass percent + UTF-8 decode."""
    if not raw_seg:
        return None, Diagnostic("BAD_GRAMMAR", 400, slot=slot, message="Empty segment")

    out = bytearray()
    i = 0
    n = len(raw_seg)
    while i < n:
        b = raw_seg[i]
        if b == 0x25:  # '%'
            if i + 2 >= n or raw_seg[i + 1] not in HEX_BYTES or raw_seg[i + 2] not in HEX_BYTES:
                return None, Diagnostic(
                    "INVALID_ENCODING",
                    400,
                    slot=slot,
                    message="Malformed percent escape",
                )
            out.append(int(raw_seg[i + 1 : i + 3].decode("ascii"), 16))
            i += 3
            continue

        if b < 0x20 or b == 0x7F or b == 0x20 or b >= 0x80:
            return None, Diagnostic(
                "INVALID_ENCODING",
                400,
                slot=slot,
                message="Raw control, whitespace, or non-ASCII byte in segment",
            )

        if b not in RAW_SEGMENT_ALLOWED_BYTES:
            return None, Diagnostic(
                "INVALID_ENCODING",
                400,
                slot=slot,
                message=f"Illegal raw character 0x{b:02x} in segment",
            )

        out.append(b)
        i += 1

    try:
        decoded = bytes(out).decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None, Diagnostic(
            "INVALID_ENCODING",
            400,
            slot=slot,
            message="Invalid UTF-8 byte sequence",
        )

    if decoded in RESERVED_VALUES:
        return None, Diagnostic(
            "RESERVED_VALUE",
            400,
            slot=slot,
            message=f"Reserved value {decoded!r}",
        )

    return decoded, None


def _check_control_chars(decoded: str, *, allow_lf_tab: bool, slot: int) -> Diagnostic | None:
    for ch in decoded:
        code = ord(ch)
        if code == 0x7F:
            return Diagnostic("INVALID_ENCODING", 400, slot=slot, message="DEL control character forbidden")
        if code < 0x20:
            if allow_lf_tab and code in (0x09, 0x0A):
                continue
            return Diagnostic(
                "INVALID_ENCODING",
                400,
                slot=slot,
                message=f"Forbidden C0 control 0x{code:02x}",
            )
    return None


def _parse_slot_ref(
    decoded: str,
    *,
    current_slot: int,
    slot_returns: list[str],
    allowed_types: frozenset[str],
) -> tuple[SlotRef | None, Diagnostic | None]:
    raw_idx = decoded[1:]
    if not POSITIVE_INT_RE.fullmatch(raw_idx):
        return None, Diagnostic("BAD_REF", 422, slot=current_slot, message=f"Malformed slot ref {decoded!r}")
    ref_slot = int(raw_idx)
    if ref_slot < 1 or ref_slot >= current_slot:
        return None, Diagnostic(
            "BAD_REF",
            422,
            slot=current_slot,
            message=f"Slot reference @{ref_slot} out of range before slot {current_slot}",
        )
    actual_type = slot_returns[ref_slot - 1]
    if actual_type not in allowed_types:
        return None, Diagnostic(
            "REF_TYPE",
            422,
            slot=current_slot,
            message=f"Slot @{ref_slot} returns {actual_type}, expected one of {sorted(allowed_types)}",
        )
    return SlotRef(slot=ref_slot), None


def _validate_value(
    raw_seg: bytes,
    kind: str,
    *,
    current_slot: int,
    slot_returns: list[str],
    limits: Limits,
) -> tuple[Any, Diagnostic | None]:
    decoded, diag = _strict_percent_decode(raw_seg, slot=current_slot)
    if diag is not None:
        return None, diag
    assert decoded is not None

    ctrl_err = _check_control_chars(decoded, allow_lf_tab=(kind == "TEXT"), slot=current_slot)
    if ctrl_err is not None:
        return None, ctrl_err

    if kind == "TEXT":
        utf8_len = len(decoded.encode("utf-8"))
        if utf8_len < 1 or utf8_len > limits.max_text_bytes:
            return None, Diagnostic(
                "TEXT_LIMIT",
                422,
                slot=current_slot,
                message=f"TEXT length {utf8_len} exceeds 1..{limits.max_text_bytes} UTF-8 bytes",
            )
        return decoded, None

    if kind == "KEY":
        if not NAME_RE.fullmatch(decoded):
            return None, Diagnostic("INVALID_TYPE", 422, slot=current_slot, message="Invalid KEY syntax")
        return decoded, None

    if kind == "PRIO":
        if decoded not in VALID_PRIOS:
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message="PRIO must be low, normal, or high"
            )
        return decoded, None

    if kind in ("DUE", "DATE"):
        m = DUE_RE.fullmatch(decoded)
        if not m:
            return None, Diagnostic("INVALID_TYPE", 422, slot=current_slot, message="DATE must be YYYY-MM-DD")
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 1 or y > 9999:
            return None, Diagnostic("INVALID_TYPE", 422, slot=current_slot, message="DATE year out of range")
        try:
            datetime.date(y, mo, d)
        except ValueError:
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message="Invalid Gregorian calendar date"
            )
        return decoded, None

    if kind == "TICKET":
        if not is_valid_ticket(decoded):
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message="Invalid ticket identifier"
            )
        return decoded, None

    if kind == "INT":
        if not POSITIVE_INT_RE.fullmatch(decoded):
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message="Expected positive integer"
            )
        val = int(decoded)
        if val < 1 or val > MAX_INT64:
            return None, Diagnostic("INVALID_TYPE", 422, slot=current_slot, message="INT out of int64 range")
        return val, None

    if kind.startswith("QUALIFIED."):
        from pcp.lp import QUALIFIED_REF

        expected_type = kind[10:]
        m = QUALIFIED_REF.fullmatch(decoded)
        if not m or m.group("type") != expected_type:
            return None, Diagnostic(
                "INVALID_TYPE",
                422,
                slot=current_slot,
                message=f"Expected directory-qualified workspace:{expected_type}.N reference",
            )
        obj_id = int(m.group("id"))
        if obj_id < 1 or obj_id > MAX_INT64:
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message=f"{kind} ID out of int64 range"
            )
        return decoded, None

    if kind.startswith("ID."):
        expected_type = kind[3:]
        if decoded.startswith("@"):
            return _parse_slot_ref(
                decoded,
                current_slot=current_slot,
                slot_returns=slot_returns,
                allowed_types=frozenset((expected_type,)),
            )
        if not POSITIVE_INT_RE.fullmatch(decoded):
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message=f"Expected positive {kind}"
            )
        val = int(decoded)
        if val < 1 or val > MAX_INT64:
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message=f"{kind} out of int64 range"
            )
        return val, None

    if kind == "REF":
        if decoded.startswith("@"):
            return _parse_slot_ref(
                decoded,
                current_slot=current_slot,
                slot_returns=slot_returns,
                allowed_types=REFERENCABLE_TYPES,
            )
        m = LITERAL_REF_RE.fullmatch(decoded)
        if not m:
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message="REF must be note.N, task.N, dd.N, or @slot"
            )
        obj_type = m.group(1)
        obj_id = int(m.group(2))
        if obj_id < 1 or obj_id > MAX_INT64:
            return None, Diagnostic(
                "INVALID_TYPE", 422, slot=current_slot, message="REF ID out of int64 range"
            )
        return LiteralRef(obj_type=obj_type, obj_id=obj_id), None

    return None, Diagnostic("INVALID_TYPE", 422, slot=current_slot, message=f"Unknown parameter kind {kind}")


def _parse_option_group(
    group: list[bytes],
    *,
    seen_opts: set[str],
    opts_state: dict[str, Any],
) -> Diagnostic | None:
    """Validate and record one `opt/...` directive group."""
    for seg in group:
        for b in seg:
            if b < 0x20 or b == 0x7F or b == 0x20 or b >= 0x80:
                return Diagnostic("INVALID_ENCODING", 400, message="Invalid byte in option")

    if len(group) < 2:
        return Diagnostic("BAD_GRAMMAR", 400, message="Incomplete option group")

    try:
        parts = [seg.decode("ascii") for seg in group]
    except UnicodeDecodeError:
        return Diagnostic("INVALID_ENCODING", 400, message="Non-ASCII option")

    kind = parts[1]
    if kind == "by":
        if len(group) != 3 or kind in seen_opts:
            return Diagnostic("INVALID_OPTION", 422, message="Expected one opt/by/{label}")
        label, error = _strict_percent_decode(group[2], slot=None)
        if error is not None:
            return error
        if label is None or not valid_actor_label(label):
            return Diagnostic("INVALID_OPTION", 422, message="Invalid attribution label")
        seen_opts.add(kind)
        opts_state["claimed_by"] = label
        return None

    if kind == "expect":
        if len(parts) != 3 or not parts[2].startswith("v"):
            return Diagnostic("INVALID_OPTION", 422, message="Expected opt/expect/v<version>")
        ver_str = parts[2][1:]
        if not VERSION_RE.fullmatch(ver_str):
            return Diagnostic("INVALID_OPTION", 422, message="Invalid version in opt/expect")
        ver = int(ver_str)
        if ver > MAX_INT64:
            return Diagnostic("INVALID_OPTION", 422, message="Version exceeds int64 max")
        if "expect" in seen_opts:
            return Diagnostic("INVALID_OPTION", 422, message="Duplicate opt/expect directive")
        seen_opts.add("expect")
        opts_state["expect_version"] = ver
        return None

    if kind == "dry_run":
        if len(parts) != 2:
            return Diagnostic("INVALID_OPTION", 422, message="opt/dry_run takes no arguments")
        if "dry_run" in seen_opts:
            return Diagnostic("INVALID_OPTION", 422, message="Duplicate opt/dry_run directive")
        seen_opts.add("dry_run")
        opts_state["dry_run"] = True
        return None

    if kind == "lenient":
        if len(parts) != 2:
            return Diagnostic("INVALID_OPTION", 422, message="opt/lenient takes no arguments")
        if "lenient" in seen_opts:
            return Diagnostic("INVALID_OPTION", 422, message="Duplicate opt/lenient directive")
        seen_opts.add("lenient")
        opts_state["lenient"] = True
        return None

    if kind == "view":
        if len(parts) != 3 or parts[2] != "receipt":
            return Diagnostic("INVALID_OPTION", 422, message="Only opt/view/receipt is defined")
        if "view" in seen_opts:
            return Diagnostic("INVALID_OPTION", 422, message="Duplicate opt/view directive")
        seen_opts.add("view")
        opts_state["view_receipt"] = True
        return None

    return Diagnostic("INVALID_OPTION", 422, message=f"Unknown directive opt/{kind}")


def compile_program(
    program_bytes: bytes,
    registry: Registry,
    limits: Limits | None = None,
) -> CompileResult:
    """Compile raw ASCII NBL 0.1 program bytes into a typed Plan or static Diagnostic."""
    lim = limits or Limits()
    if program_bytes is None:
        return _err("RAW_PATH_REQUIRED", 501, message="Raw program bytes are required")
    if not isinstance(program_bytes, (bytes, bytearray)):
        return _err("INVALID_ENCODING", 400, message="Program must be raw bytes")
    raw = bytes(program_bytes)

    # Non-ASCII check before splitting (P01-P90 contract: raw C0/space/illegal chars in value
    # segments are checked per-slot during value decoding so slot numbers match P41/P79/P80).
    for b in raw:
        if b >= 0x80:
            return _err("INVALID_ENCODING", 400, message="Non-ASCII byte in program")

    if len(raw) > lim.max_program_bytes:
        return _err(
            "URI_TOO_LONG",
            414,
            message=f"Program length {len(raw)} exceeds {lim.max_program_bytes} ASCII bytes",
        )

    segments = raw.split(b"/")
    # Empty program or empty segments (leading slash, trailing slash, double slash) -> BAD_GRAMMAR (P21)
    if any(seg == b"" for seg in segments):
        return _err("BAD_GRAMMAR", 400, message="Empty path segment in program")

    # Split into groups separated by exact raw `--`
    groups: list[list[bytes]] = []
    cur: list[bytes] = []
    for seg in segments:
        if seg == b"--":
            if not cur:
                return _err("BAD_GRAMMAR", 400, message="Leading or consecutive -- separator")
            groups.append(cur)
            cur = []
        else:
            cur.append(seg)
    if not cur:
        return _err("BAD_GRAMMAR", 400, message="Trailing -- separator")
    groups.append(cur)

    # Structural check on all groups before operation typing (matches P28/P29: slot=None)
    if any(len(grp) < 2 for grp in groups):
        return _err("BAD_GRAMMAR", 400, message="Group requires at least group/name")

    # Parse leading directives (`opt/...`) before operations
    seen_opts: set[str] = set()
    opts_state: dict[str, Any] = {
        "expect_version": None,
        "dry_run": False,
        "lenient": False,
        "view_receipt": False,
    }
    compiled_ops: list[Operation] = []
    slot_returns: list[str] = []

    for grp in groups:
        raw_group = grp[0].decode("ascii")
        raw_op = grp[1].decode("ascii")
        if not NAME_RE.fullmatch(raw_group) or not NAME_RE.fullmatch(raw_op):
            return _err(
                "BAD_GRAMMAR",
                400,
                message="Operation group and name must match [a-z][a-z0-9_]{0,31}",
            )

        if raw_group == "opt":
            if compiled_ops:
                return _err(
                    "INVALID_OPTION",
                    422,
                    message="Directives must precede all operations",
                )
            opt_err = _parse_option_group(grp, seen_opts=seen_opts, opts_state=opts_state)
            if opt_err is not None:
                return CompileResult(diagnostic=opt_err)
            continue

        slot_num = len(compiled_ops) + 1
        if slot_num > lim.max_batch_ops:
            return _err(
                "TOO_MANY_OPS",
                422,
                message=f"Batch exceeds max_batch_ops={lim.max_batch_ops}",
            )

        if raw_group in EXTERNAL_RESERVED_GROUPS:
            return _err(
                "EXTERNAL_UNSUPPORTED",
                422,
                slot=slot_num,
                message=f"External namespace {raw_group}/* is reserved and unsupported in this profile",
            )

        op_name = f"{raw_group}/{raw_op}"
        spec = registry.get(op_name)
        if spec is None:
            return _err("UNKNOWN_OP", 422, slot=slot_num, message=f"Unknown or disabled operation {op_name}")

        value_segs = grp[2:]
        req_count = len(spec.positionals)
        if len(value_segs) < req_count:
            return _err(
                "MISSING_ARG",
                422,
                slot=slot_num,
                message=f"{op_name} requires {req_count} positional argument(s)",
            )

        parsed_args: list[Any] = []
        for pos_idx, param_spec in enumerate(spec.positionals):
            val, diag = _validate_value(
                value_segs[pos_idx],
                param_spec.kind,
                current_slot=slot_num,
                slot_returns=slot_returns,
                limits=lim,
            )
            if diag is not None:
                return CompileResult(diagnostic=diag)
            parsed_args.append(val)

        parsed_kwargs: dict[str, Any] = {}
        for opt_seg in value_segs[req_count:]:
            if b"=" not in opt_seg:
                return _err(
                    "INVALID_PARAM",
                    422,
                    slot=slot_num,
                    message="Optional parameter must have key=value syntax",
                )
            raw_key, raw_val = opt_seg.split(b"=", 1)
            if not raw_key or not raw_val:
                return _err(
                    "INVALID_PARAM",
                    422,
                    slot=slot_num,
                    message="Empty parameter key or value",
                )
            key = raw_key.decode("ascii")
            if not NAME_RE.fullmatch(key) or key not in spec.optionals:
                return _err(
                    "INVALID_PARAM",
                    422,
                    slot=slot_num,
                    message=f"Unknown parameter {key!r} for {op_name}",
                )
            if key in parsed_kwargs:
                return _err(
                    "INVALID_PARAM",
                    422,
                    slot=slot_num,
                    message=f"Duplicate parameter {key!r} for {op_name}",
                )
            param_spec = spec.optionals[key]
            val, diag = _validate_value(
                raw_val,
                param_spec.kind,
                current_slot=slot_num,
                slot_returns=slot_returns,
                limits=lim,
            )
            if diag is not None:
                return CompileResult(diagnostic=diag)
            parsed_kwargs[key] = val

        compiled_ops.append(
            Operation(
                slot=slot_num,
                op=op_name,
                args=tuple(parsed_args),
                kwargs=parsed_kwargs,
                returns=spec.returns,
                module=spec.module,
                access=spec.access,
                effect=spec.effect,
            )
        )
        slot_returns.append(spec.returns)

    if not compiled_ops:
        return _err("EMPTY_BATCH", 400, message="Batch contains directives but no operations")

    plan_opts = PlanOptions(**opts_state)

    # Ticket isolation constraint (§7.1, P68, P69): whole-plan check (slot=None)
    if any(op.op in TICKET_ISOLATED_OPS for op in compiled_ops):
        if len(compiled_ops) != 1 or plan_opts.lenient:
            return _err(
                "TICKET_ISOLATION",
                422,
                message="Ticket confirmation/cancellation must be the sole operation and cannot be combined with opt/lenient",
            )

    return CompileResult(plan=Plan(opts=plan_opts, ops=tuple(compiled_ops)))
