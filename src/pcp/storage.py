"""SQLite multi-workspace, multi-grant store and transactional NBL 0.1 executor (§§6, 7, 11, 12, 14)."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pcp.applications.loader import Applications
from pcp.applications.manifest import Link, operation_program
from pcp.applications.runtime import WORKSPACE, Application
from pcp.identifiers import (
    generate_cap,
    hash_cap,
    sha256_bytes,
)
from pcp.identifiers import generate_ticket as generate_ticket
from pcp.landing import Landing, Section
from pcp.lp import (
    DEAD_DROP,
    DISCOVERY,
    FEDERATION,
    SERVICES,
    LPError,
    normalize_modules,
    select_primary,
    validate_profile,
)
from pcp.nbl.compiler import valid_actor_label
from pcp.nbl.registry import (
    ALL_STANDARD_MODULES,
    Registry,
)
from pcp.nbl.types import LiteralRef, Operation, Plan, SlotRef, SlotResult
from pcp.policy import extra_stage, required_by, validate_policy

ClockFn = Callable[[], float]


def epoch_to_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class WorkspaceRecord:
    id: int
    slug: str
    name: str
    project: str
    version: int
    created_at: str
    config: dict[str, Any] = field(default_factory=dict)

    @property
    def expect_policy(self) -> str:
        return validate_policy(self.config.get("expect_policy", "off"))


@dataclass(frozen=True)
class GrantScope:
    scope_label: str | None = None
    title_suffix: str | None = None
    allowed_note_ids: frozenset[int] | None = None
    allowed_task_ids: frozenset[int] | None = None
    allowed_dd_ids: frozenset[int] | None = None
    allowed_memory_keys: frozenset[str] | None = None
    allowed_ops: frozenset[str] | None = None
    partial: bool = False
    max_entry_notes: int | None = None
    landing: Landing | None = None
    app: Link | None = None

    @classmethod
    def from_json(cls, raw: str | None) -> "GrantScope":
        if not raw:
            return cls()
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return cls()
        if not isinstance(data, dict) or not data:
            return cls()

        def _int_set(key: str) -> frozenset[int] | None:
            val = data.get(key)
            if val is None:
                return None
            return frozenset(int(x) for x in val)

        def _str_set(key: str) -> frozenset[str] | None:
            val = data.get(key)
            if val is None:
                return None
            return frozenset(str(x) for x in val)

        return cls(
            scope_label=str(data["scope_label"]) if data.get("scope_label") is not None else None,
            title_suffix=str(data["title_suffix"]) if data.get("title_suffix") is not None else None,
            allowed_note_ids=_int_set("allowed_note_ids"),
            allowed_task_ids=_int_set("allowed_task_ids"),
            allowed_dd_ids=_int_set("allowed_dd_ids"),
            allowed_memory_keys=_str_set("allowed_memory_keys"),
            allowed_ops=_str_set("allowed_ops"),
            partial=bool(data.get("partial", False)),
            app=Link(**data["app"]) if data.get("app") else None,
            landing=Landing.from_dict(data["landing"]) if data.get("landing") else None,
            max_entry_notes=int(data["max_entry_notes"]) if data.get("max_entry_notes") is not None else None,
        )

    def to_json(self) -> str:
        out: dict[str, Any] = {}
        if self.scope_label is not None:
            out["scope_label"] = self.scope_label
        if self.title_suffix is not None:
            out["title_suffix"] = self.title_suffix
        if self.allowed_note_ids is not None:
            out["allowed_note_ids"] = sorted(self.allowed_note_ids)
        if self.allowed_task_ids is not None:
            out["allowed_task_ids"] = sorted(self.allowed_task_ids)
        if self.allowed_dd_ids is not None:
            out["allowed_dd_ids"] = sorted(self.allowed_dd_ids)
        if self.allowed_memory_keys is not None:
            out["allowed_memory_keys"] = sorted(self.allowed_memory_keys)
        if self.allowed_ops is not None:
            out["allowed_ops"] = sorted(self.allowed_ops)
        if self.partial:
            out["partial"] = True
        if self.app is not None:
            out["app"] = asdict(self.app)
        if self.landing is not None:
            out["landing"] = asdict(self.landing)
        if self.max_entry_notes is not None:
            out["max_entry_notes"] = self.max_entry_notes
        return json.dumps(out, separators=(",", ":"))

    @property
    def is_restricted(self) -> bool:
        return (
            self.partial
            or self.allowed_note_ids is not None
            or self.allowed_task_ids is not None
            or self.allowed_dd_ids is not None
            or self.allowed_memory_keys is not None
            or self.max_entry_notes is not None
        )


_COLLECTION_MODULE_MAP = {
    "note": "std.note",
    "notes": "std.note",
    "task": "std.task",
    "tasks": "std.task",
    "dd": "std.board",
    "board": "std.board",
    "memory": "std.memory",
    "mem": "std.memory",
}


@dataclass(frozen=True)
class GrantRecord:
    id: int
    workspace_id: int
    cap_prefix: str
    label: str
    modules: tuple[str, ...]
    revoked: bool
    expires_at: float | None
    created_at: str
    revoked_at: str | None
    last_used_at: str | None
    protocol_version: str = "0.4"
    scope: GrantScope = field(default_factory=GrantScope)
    application: Application | None = field(default=WORKSPACE, compare=False, repr=False)

    @property
    def module_set(self) -> set[str]:
        return set(self.modules)

    def allows_collection(self, collection: str) -> bool:
        if self.scope.app:
            return False
        req_mod = _COLLECTION_MODULE_MAP.get(collection)
        if req_mod is None:
            return False
        mods = self.module_set
        has_any_std = any(m.startswith("std.") for m in mods)
        if has_any_std and req_mod not in mods:
            return False
        return True

    def can_see_note(self, note_id: int) -> bool:
        if not self.allows_collection("note"):
            return False
        if self.scope.allowed_note_ids is not None and note_id not in self.scope.allowed_note_ids:
            return False
        return True

    def can_see_task(self, task_id: int) -> bool:
        if not self.allows_collection("task"):
            return False
        if self.scope.allowed_task_ids is not None and task_id not in self.scope.allowed_task_ids:
            return False
        return True

    def can_see_dd(self, dd_id: int) -> bool:
        if not self.allows_collection("dd"):
            return False
        if self.scope.allowed_dd_ids is not None and dd_id not in self.scope.allowed_dd_ids:
            return False
        return True

    def can_see_memory(self, key: str) -> bool:
        if not self.allows_collection("memory"):
            return False
        if self.scope.allowed_memory_keys is not None and key not in self.scope.allowed_memory_keys:
            return False
        return True

    def can_see_object(self, obj_type: str, obj_id: int) -> bool:
        if obj_type == "note":
            return self.can_see_note(obj_id)
        if obj_type == "task":
            return self.can_see_task(obj_id)
        if obj_type == "dd":
            return self.can_see_dd(obj_id)
        return False

    def allowed_registry(self, base: Registry | None = None) -> Registry:
        if "nbl.batch" not in self.module_set or self.application is None:
            return Registry([])
        if base is None:
            from pcp.nbl.registry import LP_EXTENSION_SPECS

            specs = list(self.application.registry.all_specs())
            if not self.scope.app and {DISCOVERY, FEDERATION, DEAD_DROP, "std.board"} <= self.module_set:
                specs.extend(LP_EXTENSION_SPECS)
            base = Registry(specs)
        return base.filter_by_modules(self.module_set, allowed_ops=self.scope.allowed_ops)

    @property
    def is_writable(self) -> bool:
        if "core.write" not in self.module_set or "nbl.batch" not in self.module_set:
            return False
        return any(s.access == "write" for s in self.allowed_registry().all_specs())


@dataclass(frozen=True)
class NoteRecord:
    id: int
    content: str
    revision: int
    deleted: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class TaskRecord:
    id: int
    title: str
    status: str
    prio: str
    due: str | None
    ref_type: str | None
    ref_id: int | None
    ref_deleted: bool
    revision: int
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class MemoryRecord:
    key: str
    revision: int
    content: str
    created_at: str


@dataclass(frozen=True)
class BoardRecord:
    id: int
    content: str
    status: str
    parent_id: int | None
    ref_type: str | None
    ref_id: int | None
    ref_deleted: bool
    created_at: str
    claimed_at: str | None
    origin_directory: str | None = None
    origin_workspace: str | None = None
    origin_type: str | None = None
    origin_id: int | None = None
    origin_revision: int | None = None


@dataclass(frozen=True)
class ReceiptRecord:
    workspace_id: int
    grant_id: int
    nonce: str
    program_sha256: str
    result: str
    code: str
    mode: str
    ok_count: int
    total_count: int
    executed_state: int
    at_utc: str
    slots: tuple[SlotResult, ...]
    history_id: int = 0
    grant_label: str | None = None
    claimed_by: str | None = None


@dataclass(frozen=True)
class TicketRecord:
    id: str
    workspace_id: int
    grant_id: int
    target_type: str
    target_id: int
    target_revision: int
    status: str
    created_at: str
    expires_at: float
    resolved_at: str | None
    current_note: NoteRecord | None = None
    target_visible: bool = False

    def is_actionable(self, *, now_ts: float, grant_id: int) -> bool:
        return (
            self.grant_id == grant_id
            and self.status == "STAGED"
            and now_ts < self.expires_at
            and self.target_visible
            and self.current_note is not None
            and not self.current_note.deleted
            and self.current_note.revision == self.target_revision
        )

    def remaining_seconds(self, now_ts: float) -> int:
        return max(0, int(round(self.expires_at - now_ts)))


@dataclass(frozen=True)
class WorkspaceSnapshot:
    workspace: WorkspaceRecord
    notes: tuple[NoteRecord, ...]
    tasks: tuple[TaskRecord, ...]
    board: tuple[BoardRecord, ...]
    memory: tuple[MemoryRecord, ...]
    has_more_notes: bool = False
    has_more_tasks: bool = False
    has_more_board: bool = False
    has_more_memory: bool = False
    saved_searches: tuple[tuple[str, tuple[NoteRecord, ...], bool], ...] = ()
    app_result: SlotResult | None = None
    # Configured dependencies outside the current page. Never render these as list entries.
    extra_inputs: frozenset[tuple[str, str]] = frozenset()


@dataclass(frozen=True)
class BatchExecutionOutcome:
    http_status: int
    result: str  # OK, PARTIAL, ERROR
    code: str
    mode: str | None = None
    ok_count: int = 0
    total_count: int = 0
    executed_state: int | None = None
    current_state: int | None = None
    at_utc: str | None = None
    original_code: str | None = None
    expected_version: int | None = None
    error_slot: int | None = None
    slots: tuple[SlotResult, ...] = ()
    snapshot: WorkspaceSnapshot | None = None
    dry_run_plan: Plan | None = None
    suppress_snapshot: bool = False
    receipt_stored: bool = False
    receipt_nonce: str | None = None
    live_ticket: TicketRecord | None = None
    error_target: tuple[str, int] | None = None
    grant_label: str | None = None
    claimed_by: str | None = None
    expect_required_by: str | None = None
    deleted_notes: frozenset[int] = frozenset()
    search_terms: dict[int, str] = field(default_factory=dict)
    now_ts: float | None = None


class _DomainError(Exception):
    def __init__(
        self,
        code: str,
        http_status: int,
        target: str = "",
        *,
        error_target: tuple[str, int] | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status
        self.target = target
        self.error_target = error_target


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS workspaces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 0,
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS counters (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    entity TEXT NOT NULL,
    next_id INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (workspace_id, entity)
);

CREATE TABLE IF NOT EXISTS grants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    cap_hash TEXT NOT NULL UNIQUE,
    cap_prefix TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT 'default',
    protocol_version TEXT NOT NULL DEFAULT '0.4',
    modules_json TEXT NOT NULL,
    scope_json TEXT NOT NULL DEFAULT '{}',
    revoked INTEGER NOT NULL DEFAULT 0,
    expires_at REAL,
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    last_used_at TEXT
);

CREATE TABLE IF NOT EXISTS notes (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    id INTEGER NOT NULL,
    content TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, id)
);

CREATE TABLE IF NOT EXISTS service_jobs (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    id INTEGER NOT NULL,
    grant_id INTEGER NOT NULL REFERENCES grants(id) ON DELETE CASCADE,
    service TEXT NOT NULL,
    service_version TEXT NOT NULL,
    note_id INTEGER NOT NULL,
    note_revision INTEGER NOT NULL,
    note_text TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ACCEPTED','RUNNING','SUCCEEDED','FAILED','UNKNOWN')),
    observed_at TEXT,
    PRIMARY KEY (workspace_id, id)
);

CREATE TABLE IF NOT EXISTS tasks (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    id INTEGER NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    prio TEXT NOT NULL DEFAULT 'normal',
    due TEXT,
    ref_type TEXT,
    ref_id INTEGER,
    revision INTEGER NOT NULL DEFAULT 1,
    deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    PRIMARY KEY (workspace_id, id)
);

CREATE TABLE IF NOT EXISTS memory_revisions (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, key, revision)
);

CREATE TABLE IF NOT EXISTS board_posts (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    id INTEGER NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    parent_id INTEGER,
    ref_type TEXT,
    ref_id INTEGER,
    claimed_by_grant_id INTEGER,
    claimed_at TEXT,
    origin_directory TEXT,
    origin_workspace TEXT,
    origin_type TEXT,
    origin_id INTEGER,
    origin_revision INTEGER,
    deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, id)
);

CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    grant_id INTEGER NOT NULL REFERENCES grants(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL,
    target_id INTEGER NOT NULL,
    target_revision INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'STAGED',
    created_at TEXT NOT NULL,
    expires_at REAL NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS programs (
    short TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    grant_id INTEGER NOT NULL REFERENCES grants(id) ON DELETE CASCADE,
    registration_nonce TEXT NOT NULL,
    registration_digest TEXT NOT NULL,
    run_nonce TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('DRAFT','SEALED','EXECUTED','REVOKED','EXPIRED')),
    expires_at REAL NOT NULL,
    body BLOB,
    UNIQUE (workspace_id, grant_id, registration_nonce),
    UNIQUE (workspace_id, grant_id, run_nonce)
);
CREATE INDEX IF NOT EXISTS program_expiry ON programs(expires_at);
CREATE TABLE IF NOT EXISTS program_chunks (
    short TEXT NOT NULL REFERENCES programs(short) ON DELETE CASCADE,
    part INTEGER NOT NULL,
    payload BLOB NOT NULL,
    PRIMARY KEY (short, part)
);

CREATE TABLE IF NOT EXISTS application_state (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    installation TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (workspace_id, installation, key)
);

CREATE TABLE IF NOT EXISTS receipts (
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    grant_id INTEGER NOT NULL REFERENCES grants(id) ON DELETE CASCADE,
    nonce TEXT NOT NULL,
    program_sha256 TEXT NOT NULL,
    result TEXT NOT NULL,
    code TEXT NOT NULL,
    mode TEXT NOT NULL,
    ok_count INTEGER NOT NULL,
    total_count INTEGER NOT NULL,
    executed_state INTEGER NOT NULL,
    at_utc TEXT NOT NULL,
    slots_json TEXT NOT NULL,
    history_id INTEGER,
    grant_label TEXT,
    claimed_by TEXT,
    PRIMARY KEY (workspace_id, grant_id, nonce)
);
"""


def _is_busy_error(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


class Storage:
    """SQLite persistence and transactional NBL 0.1 engine."""

    def __init__(
        self,
        db_path: Path,
        *,
        confirm_ttl_seconds: int = 60,
        busy_timeout_ms: int = 2000,
        clock: ClockFn | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.applications = Applications(self.db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.confirm_ttl_seconds = confirm_ttl_seconds
        self.busy_timeout_ms = busy_timeout_ms
        self.clock: ClockFn = clock or time.time
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
            self._migrate_schema(conn)
        finally:
            conn.close()

    @staticmethod
    def _migrate_schema(conn: sqlite3.Connection) -> None:
        """Non-destructive additive migration for existing PCP 0.4 SQLite databases."""
        ws_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(workspaces)").fetchall()}
        if "config_json" not in ws_cols:
            conn.execute("ALTER TABLE workspaces ADD COLUMN config_json TEXT NOT NULL DEFAULT '{}'")

        grant_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(grants)").fetchall()}
        if "protocol_version" not in grant_cols:
            conn.execute("ALTER TABLE grants ADD COLUMN protocol_version TEXT NOT NULL DEFAULT '0.4'")
        if "scope_json" not in grant_cols:
            conn.execute("ALTER TABLE grants ADD COLUMN scope_json TEXT NOT NULL DEFAULT '{}'")

        receipt_cols = {r["name"] for r in conn.execute("PRAGMA table_info(receipts)")}
        for column, sql_type in (("history_id", "INTEGER"), ("grant_label", "TEXT"), ("claimed_by", "TEXT")):
            if column not in receipt_cols:
                conn.execute(f"ALTER TABLE receipts ADD COLUMN {column} {sql_type}")
        # Persist an explicit cursor even for pre-upgrade rows. Never infer authors retrospectively.
        conn.execute("UPDATE receipts SET history_id = rowid WHERE history_id IS NULL")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS receipt_order ON receipts(workspace_id, history_id)")

        board_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(board_posts)").fetchall()}
        for column, sql_type in (
            ("origin_directory", "TEXT"),
            ("origin_workspace", "TEXT"),
            ("origin_type", "TEXT"),
            ("origin_id", "INTEGER"),
            ("origin_revision", "INTEGER"),
        ):
            if column not in board_cols:
                conn.execute(f"ALTER TABLE board_posts ADD COLUMN {column} {sql_type}")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS board_post_delivery_key
            ON board_posts(workspace_id, origin_directory, origin_workspace, origin_type, origin_id, origin_revision)
            WHERE origin_directory IS NOT NULL
            """
        )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=self.busy_timeout_ms / 1000.0,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)}")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # ── Workspaces & Grants ─────────────────────────────────────────────

    def create_workspace(
        self,
        *,
        slug: str,
        name: str,
        project: str = "",
        initial_version: int = 0,
        config: dict[str, Any] | None = None,
    ) -> WorkspaceRecord:
        now_iso = epoch_to_iso(self.clock())
        cfg = dict(config or {})
        validate_policy(cfg.get("expect_policy", "off"))
        if "lp" in cfg:
            validate_profile(slug, cfg["lp"])
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "INSERT INTO workspaces (slug, name, project, version, config_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (slug, name, project, initial_version, json.dumps(cfg, separators=(",", ":")), now_iso),
            )
            ws_id = int(cur.lastrowid)
            for entity in ("note", "task", "dd"):
                conn.execute(
                    "INSERT INTO counters (workspace_id, entity, next_id) VALUES (?, ?, 1)",
                    (ws_id, entity),
                )
            conn.execute("COMMIT")
            return WorkspaceRecord(
                id=ws_id,
                slug=slug,
                name=name,
                project=project,
                version=initial_version,
                created_at=now_iso,
                config=cfg,
            )
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def set_workspace_config(self, workspace_id: int, config: dict[str, Any], *, merge: bool = False) -> None:
        validate_policy(config.get("expect_policy", "off"))
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = self._get_workspace_locked(conn, workspace_id)
            if merge:
                config = existing.config | config
            if "lp" in config:
                validate_profile(existing.slug, config["lp"])
            elif "lp" in existing.config:
                raise ValueError("Keep the LP profile when replacing workspace settings")
            conn.execute(
                "UPDATE workspaces SET config_json = ? WHERE id = ?",
                (json.dumps(config, separators=(",", ":")), workspace_id),
            )
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_workspace_by_slug(self, slug: str) -> WorkspaceRecord | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM workspaces WHERE slug = ?", (slug,)).fetchone()
            return self._row_to_workspace(row) if row else None
        finally:
            conn.close()

    def list_workspaces(self) -> list[WorkspaceRecord]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM workspaces ORDER BY id ASC").fetchall()
            return [self._row_to_workspace(r) for r in rows]
        finally:
            conn.close()

    def set_next_id(self, workspace_id: int, entity: str, next_id: int) -> None:
        """Advance an entity's next-ID allocator (useful for fixtures like P01)."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO counters (workspace_id, entity, next_id) VALUES (?, ?, ?)
                ON CONFLICT(workspace_id, entity) DO UPDATE SET next_id = excluded.next_id
                """,
                (workspace_id, entity, next_id),
            )
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_workspace_version(self, workspace_id: int) -> int | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT version FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
            return int(row["version"]) if row is not None else None
        finally:
            conn.close()

    def grant_is_active(self, grant_id: int, *, now_ts: float) -> bool:
        """H37 guard: a revoked or expired grant must not be served from caches."""
        conn = self._connect()
        try:
            return self._lookup_active_grant_by_id(conn, grant_id, now_ts=now_ts) is not None
        finally:
            conn.close()

    def reader_cache_stamp(
        self,
        cap: str,
        protocol_version: str,
        nonce: str | None,
    ) -> tuple | None:
        """One snapshot covers permissions, configuration and non-versioned guards."""
        conn = self._connect()
        try:
            now = self.clock()
            row = conn.execute(
                """
                SELECT g.id, w.id, w.version, w.config_json, g.modules_json, g.scope_json, g.label
                FROM grants g JOIN workspaces w ON w.id = g.workspace_id
                WHERE g.cap_hash = ? AND g.protocol_version = ? AND NOT g.revoked
                  AND (g.expires_at IS NULL OR g.expires_at > ?)
                  AND NOT EXISTS (SELECT 1 FROM tickets t WHERE t.workspace_id = w.id
                                  AND t.status = 'STAGED' AND t.expires_at > ?)
                  AND NOT EXISTS (SELECT 1 FROM receipts r WHERE r.workspace_id = w.id
                                  AND r.grant_id = g.id AND r.nonce = ?)
                """,
                (hash_cap(cap), protocol_version, now, now, nonce),
            ).fetchone()
            # Application READ handlers may depend on live data outside the workspace.
            if row and GrantScope.from_json(row["scope_json"]).app:
                return None
            return tuple(row) if row is not None else None
        finally:
            conn.close()

    def set_workspace_version(self, workspace_id: int, version: int) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE workspaces SET version = ? WHERE id = ?", (version, workspace_id))
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def app_access(
        self,
        app_id: str,
        *,
        writable: bool = False,
        inputs=None,
        fields=None,
        limits=None,
    ) -> tuple[tuple[str, ...], GrantScope]:
        app = self.applications.get(app_id)
        link = app.manifest.link(app.installation, inputs, fields, limits)
        modules = ("core.read", "core.next", "nbl.batch", f"app.{app.id}")
        if writable and any(s.access == "write" for s in app.registry.all_specs()):
            modules += ("core.write",)
        return modules, GrantScope(app=link)

    def create_grant(
        self,
        workspace_id: int,
        *,
        label: str = "default",
        modules: tuple[str, ...] | list[str] = ALL_STANDARD_MODULES,
        protocol_version: str = "0.4",
        scope: GrantScope | None = None,
        ttl_seconds: int | None = None,
        raw_cap: str | None = None,
    ) -> tuple[str, GrantRecord]:
        if protocol_version not in ("0.4", "0.5"):
            raise ValueError(f"Unsupported protocol_version {protocol_version!r}")
        cap = raw_cap or generate_cap()
        digest = hash_cap(cap)
        prefix = cap[:8]
        now_ts = self.clock()
        now_iso = epoch_to_iso(now_ts)
        expires_at = (now_ts + ttl_seconds) if ttl_seconds is not None else None
        mod_tuple = normalize_modules(modules)
        grant_scope = scope or GrantScope()
        application = self.applications.resolve(grant_scope.app)
        if SERVICES in mod_tuple and "std.note" not in mod_tuple:
            raise ValueError("lp.services requires std.note")
        if DEAD_DROP in mod_tuple and not {FEDERATION, "std.board"} <= set(mod_tuple):
            raise ValueError("lp.dead_drop requires lp.federation and std.board")
        if {DISCOVERY, FEDERATION, DEAD_DROP, SERVICES}.intersection(mod_tuple):
            if protocol_version != "0.5" or not {DISCOVERY, "core.read"} <= set(mod_tuple):
                raise ValueError("LP requires PCP 0.5, core.read and lp.discovery")
            ws = next((w for w in self.list_workspaces() if w.id == workspace_id), None)
            if ws is None or "lp" not in ws.config:
                raise ValueError("Configure the workspace LP profile first")
            profile = validate_profile(ws.slug, ws.config["lp"])
            if profile.role != "primary" and "core.write" in mod_tuple:
                raise ValueError("LP replicas are read-only")
        if grant_scope.app:
            if application is None or protocol_version != "0.5":
                raise ValueError("An active application and PCP 0.5 are required")
            if set(mod_tuple) - {
                "core.read",
                "core.next",
                "core.write",
                "core.programs",
                "core.attribution",
                "nbl.batch",
                DISCOVERY,
                FEDERATION,
                f"app.{application.id}",
            }:
                raise ValueError("Incompatible application grant modules")
            reg = application.registry.filter_by_modules(set(mod_tuple), allowed_ops=grant_scope.allowed_ops)
            if "nbl.batch" not in mod_tuple or not reg.get(application.manifest.operation):
                raise ValueError("Application landing operation must be allowed")
        elif any(m.startswith("app.") for m in mod_tuple):
            raise ValueError("Missing application binding")
        if protocol_version != "0.5" and {"core.attribution", "core.history", "core.programs"}.intersection(
            mod_tuple
        ):
            raise ValueError("These grant extensions require PCP 0.5")
        if "core.programs" in mod_tuple and "nbl.batch" not in mod_tuple:
            raise ValueError("Program registration requires a batch-capable grant")
        if "core.attribution" in mod_tuple and not valid_actor_label(label):
            raise ValueError("Invalid public agent label")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                INSERT INTO grants (
                    workspace_id, cap_hash, cap_prefix, label,
                    protocol_version, modules_json, scope_json,
                    revoked, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    workspace_id,
                    digest,
                    prefix,
                    label,
                    protocol_version,
                    json.dumps(list(mod_tuple)),
                    grant_scope.to_json(),
                    expires_at,
                    now_iso,
                ),
            )
            gid = int(cur.lastrowid)
            conn.execute("COMMIT")
            rec = GrantRecord(
                id=gid,
                workspace_id=workspace_id,
                cap_prefix=prefix,
                label=label,
                modules=mod_tuple,
                revoked=False,
                expires_at=expires_at,
                created_at=now_iso,
                revoked_at=None,
                last_used_at=None,
                protocol_version=protocol_version,
                scope=grant_scope,
                application=application,
            )
            return cap, rec
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def list_grants(self, workspace_id: int | None = None) -> list[GrantRecord]:
        conn = self._connect()
        try:
            if workspace_id is not None:
                rows = conn.execute(
                    "SELECT * FROM grants WHERE workspace_id = ? ORDER BY id ASC", (workspace_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM grants ORDER BY id ASC").fetchall()
            return [self._row_to_grant(r) for r in rows]
        finally:
            conn.close()

    def revoke_grant(self, identifier: str, *, rotating: bool = False) -> GrantRecord | None:
        now_iso = epoch_to_iso(self.clock())
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = None
            if identifier.isdigit():
                row = conn.execute("SELECT * FROM grants WHERE id = ?", (int(identifier),)).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT * FROM grants WHERE cap_prefix = ? AND revoked = 0", (identifier,)
                ).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            if rotating and self._row_to_grant(row).application is None:
                raise ValueError("Enable the grant's original application before rotation.")
            conn.execute(
                "UPDATE grants SET revoked = 1, revoked_at = ? WHERE id = ?",
                (now_iso, row["id"]),
            )
            updated = conn.execute("SELECT * FROM grants WHERE id = ?", (row["id"],)).fetchone()
            conn.execute("COMMIT")
            return self._row_to_grant(updated)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def rotate_grant(self, identifier: str) -> tuple[str, GrantRecord] | None:
        revoked = self.revoke_grant(identifier, rotating=True)
        if revoked is None:
            return None
        return self.create_grant(
            revoked.workspace_id,
            label=revoked.label,
            modules=revoked.modules,
            protocol_version=revoked.protocol_version,
            scope=revoked.scope,
        )

    def authenticate_cap(self, cap: str, *, protocol_version: str | None = None) -> GrantRecord | None:
        """Read-only check for an active, unexpired grant matching the protocol version."""
        conn = self._connect()
        try:
            return self._lookup_active_grant(
                conn, cap, now_ts=self.clock(), protocol_version=protocol_version
            )
        finally:
            conn.close()

    def _lookup_active_grant(
        self,
        conn: sqlite3.Connection,
        cap: str,
        *,
        now_ts: float,
        protocol_version: str | None = None,
    ) -> GrantRecord | None:
        digest = hash_cap(cap)
        if protocol_version is not None:
            row = conn.execute(
                "SELECT * FROM grants WHERE cap_hash = ? AND protocol_version = ? AND revoked = 0",
                (digest, protocol_version),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM grants WHERE cap_hash = ? AND revoked = 0",
                (digest,),
            ).fetchone()
        if row is None:
            return None
        exp = row["expires_at"]
        if exp is not None and now_ts >= float(exp):
            return None
        grant = self._row_to_grant(row)
        return grant if grant.application is not None else None

    def _lookup_active_grant_by_id(
        self, conn: sqlite3.Connection, grant_id: int, *, now_ts: float
    ) -> GrantRecord | None:
        row = conn.execute(
            "SELECT * FROM grants WHERE id = ? AND revoked = 0",
            (grant_id,),
        ).fetchone()
        if row is None:
            return None
        exp = row["expires_at"]
        if exp is not None and now_ts >= float(exp):
            return None
        grant = self._row_to_grant(row)
        return grant if grant.application is not None else None

    # ── Read Views (Consistent Read Snapshot) ───────────────────────────

    def read_entry_snapshot(
        self, cap: str, *, protocol_version: str | None = None, run_application: bool = True
    ) -> tuple[GrantRecord, WorkspaceSnapshot] | None:
        conn = self._connect()
        try:
            conn.execute("BEGIN DEFERRED")
            grant = self._lookup_active_grant(
                conn, cap, now_ts=self.clock(), protocol_version=protocol_version
            )
            if grant is None:
                conn.execute("ROLLBACK")
                return None
            snap = self._build_snapshot(
                conn, grant.workspace_id, grant=grant, entry=run_application or not grant.scope.app
            )
            conn.execute("COMMIT")
            return grant, snap
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def read_list_page(
        self,
        cap: str,
        collection: str,
        *,
        before_id: int | None = None,
        limit: int = 5,
        protocol_version: str | None = None,
    ) -> tuple[GrantRecord, WorkspaceRecord, list[Any], int | None] | None:
        """Return `(grant, workspace, items, next_before_id)` using exclusive `/before/{id}` pagination (§24.1)."""
        conn = self._connect()
        try:
            conn.execute("BEGIN DEFERRED")
            grant = self._lookup_active_grant(
                conn, cap, now_ts=self.clock(), protocol_version=protocol_version
            )
            if grant is None or not grant.allows_collection(collection):
                conn.execute("ROLLBACK")
                return None
            ws = self._get_workspace_locked(conn, grant.workspace_id)
            items, next_before = self._query_list(
                conn, ws.id, collection, grant=grant, before_id=before_id, limit=limit
            )
            conn.execute("COMMIT")
            return grant, ws, items, next_before
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def read_object(
        self,
        cap: str,
        obj_type: str,
        obj_id: int,
        *,
        protocol_version: str | None = None,
    ) -> tuple[GrantRecord, WorkspaceSnapshot, Any | None] | None:
        """Return `(grant, snapshot, obj_or_None)` or `None` if grant is invalid."""
        conn = self._connect()
        try:
            conn.execute("BEGIN DEFERRED")
            grant = self._lookup_active_grant(
                conn, cap, now_ts=self.clock(), protocol_version=protocol_version
            )
            if grant is None:
                conn.execute("ROLLBACK")
                return None
            snap = self._build_snapshot(conn, grant.workspace_id, grant=grant)
            ws = snap.workspace
            obj: Any = None
            if grant.can_see_object(obj_type, obj_id):
                if obj_type == "note":
                    row = conn.execute(
                        "SELECT * FROM notes WHERE workspace_id = ? AND id = ? AND deleted = 0",
                        (ws.id, obj_id),
                    ).fetchone()
                    obj = self._row_to_note(row) if row else None
                elif obj_type == "task":
                    row = conn.execute(
                        "SELECT * FROM tasks WHERE workspace_id = ? AND id = ? AND deleted = 0",
                        (ws.id, obj_id),
                    ).fetchone()
                    obj = self._row_to_task(conn, row, grant) if row else None
                elif obj_type == "dd":
                    row = conn.execute(
                        "SELECT * FROM board_posts WHERE workspace_id = ? AND id = ? AND deleted = 0",
                        (ws.id, obj_id),
                    ).fetchone()
                    obj = self._row_to_board(conn, row, grant) if row else None
            conn.execute("COMMIT")
            return grant, snap, obj
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _load_ticket_for_slots(
        self,
        conn: sqlite3.Connection,
        *,
        ws_id: int,
        grant: GrantRecord,
        slots: tuple[SlotResult, ...] | list[SlotResult],
    ) -> TicketRecord | None:
        """Load live ticket state for the first staged deletion slot in `slots`."""
        for sr in slots:
            if (
                sr.op == "note/stage_delete"
                and sr.status == "OK"
                and sr.code == "DELETE_STAGED"
                and sr.target
            ):
                row = conn.execute(
                    "SELECT * FROM tickets WHERE id = ? AND workspace_id = ? AND grant_id = ?",
                    (sr.target, ws_id, grant.id),
                ).fetchone()
                if row is None:
                    return None
                target_id = int(row["target_id"])
                visible = grant.can_see_note(target_id)
                cur_note: NoteRecord | None = None
                if visible:
                    nrow = conn.execute(
                        "SELECT * FROM notes WHERE workspace_id = ? AND id = ?",
                        (ws_id, target_id),
                    ).fetchone()
                    if nrow is not None:
                        cur_note = self._row_to_note(nrow)
                return TicketRecord(
                    id=str(row["id"]),
                    workspace_id=int(row["workspace_id"]),
                    grant_id=int(row["grant_id"]),
                    target_type=str(row["target_type"]),
                    target_id=target_id,
                    target_revision=int(row["target_revision"]),
                    status=str(row["status"]),
                    created_at=str(row["created_at"]),
                    expires_at=float(row["expires_at"]),
                    resolved_at=row["resolved_at"],
                    current_note=cur_note,
                    target_visible=visible,
                )
        return None

    def read_receipt(
        self, cap: str, nonce: str, *, protocol_version: str | None = None
    ) -> tuple[GrantRecord, WorkspaceSnapshot, ReceiptRecord | None] | None:
        res = self.read_receipt_with_ticket(cap, nonce, protocol_version=protocol_version)
        if res is None:
            return None
        grant, snap, rec, _ticket, _now = res
        return grant, snap, rec

    def read_receipt_with_ticket(
        self, cap: str, nonce: str, *, protocol_version: str | None = None
    ) -> tuple[GrantRecord, WorkspaceSnapshot, ReceiptRecord | None, TicketRecord | None, float] | None:
        conn = self._connect()
        try:
            conn.execute("BEGIN DEFERRED")
            now_ts = self.clock()
            grant = self._lookup_active_grant(conn, cap, now_ts=now_ts, protocol_version=protocol_version)
            if grant is None:
                conn.execute("ROLLBACK")
                return None
            snap = self._build_snapshot(conn, grant.workspace_id, grant=grant)
            row = conn.execute(
                "SELECT * FROM receipts WHERE workspace_id = ? AND grant_id = ? AND nonce = ?",
                (grant.workspace_id, grant.id, nonce),
            ).fetchone()
            rec = self._row_to_receipt(row) if row else None
            live_ticket = (
                self._load_ticket_for_slots(conn, ws_id=grant.workspace_id, grant=grant, slots=rec.slots)
                if rec is not None
                else None
            )
            conn.execute("COMMIT")
            return grant, snap, rec, live_ticket, now_ts
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # ── Batch Execution Engine (§6.2, §7, §12, §14) ─────────────────────

    def execute_batch(
        self,
        *,
        cap: str,
        nonce: str,
        program_bytes: bytes,
        plan: Plan,
        protocol_version: str | None = None,
    ) -> BatchExecutionOutcome:
        """Execute a compiled NBL 0.1 Plan under PCP 0.4/0.5 transactional & replay rules."""
        conn = self._connect()
        try:
            return self._execute_transaction(
                conn,
                cap=cap,
                nonce=nonce,
                program_bytes=program_bytes,
                plan=plan,
                protocol_version=protocol_version,
            )
        finally:
            conn.close()

    def _execute_transaction(
        self,
        conn: sqlite3.Connection,
        *,
        cap: str,
        nonce: str,
        program_bytes: bytes,
        plan: Plan,
        protocol_version: str | None,
        short: str | None = None,
    ) -> BatchExecutionOutcome:
        """Finish one execution transaction, including any locked registry lookup."""
        digest = sha256_bytes(program_bytes)
        use_write_tx = plan.is_mutating and not plan.opts.dry_run
        try:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE" if use_write_tx else "BEGIN DEFERRED")
            now_ts = self.clock()
            now_iso = epoch_to_iso(now_ts)

            # Recheck active grant inside the transaction (§6.2 step 2)
            grant = self._lookup_active_grant(conn, cap, now_ts=now_ts, protocol_version=protocol_version)
            if grant is None:
                conn.execute("ROLLBACK")
                return BatchExecutionOutcome(
                    http_status=404,
                    result="ERROR",
                    code="NOT_FOUND",
                    now_ts=now_ts,
                )

            ws = self._get_workspace_locked(conn, grant.workspace_id)

            # Check replay / NONCE_REUSE before expect_version (§6.2 step 3 & H21)
            existing_row = conn.execute(
                "SELECT * FROM receipts WHERE workspace_id = ? AND grant_id = ? AND nonce = ?",
                (ws.id, grant.id, nonce),
            ).fetchone()
            if existing_row is not None:
                rec = self._row_to_receipt(existing_row)
                if rec.program_sha256 != digest:
                    snap = self._build_snapshot(conn, ws.id, grant=grant)
                    conn.execute("ROLLBACK")
                    return BatchExecutionOutcome(
                        http_status=409,
                        result="ERROR",
                        code="NONCE_REUSE",
                        current_state=ws.version,
                        snapshot=snap,
                        now_ts=now_ts,
                    )
                snap = self._build_snapshot(conn, ws.id, grant=grant)
                live_ticket = self._load_ticket_for_slots(conn, ws_id=ws.id, grant=grant, slots=rec.slots)
                deleted_notes = frozenset(
                    int(slot.target[5:])
                    for slot in rec.slots
                    if slot.target.startswith("note.")
                    and slot.target[5:].isdigit()
                    and conn.execute(
                        "SELECT 1 FROM notes WHERE workspace_id=? AND id=? AND deleted=1",
                        (ws.id, int(slot.target[5:])),
                    ).fetchone()
                )
                conn.execute("COMMIT")
                return BatchExecutionOutcome(
                    http_status=200,
                    result=rec.result,
                    code="ALREADY_APPLIED",
                    original_code=rec.code,
                    deleted_notes=deleted_notes,
                    grant_label=rec.grant_label,
                    claimed_by=rec.claimed_by,
                    mode=rec.mode,
                    ok_count=rec.ok_count,
                    total_count=rec.total_count,
                    executed_state=rec.executed_state,
                    current_state=ws.version,
                    at_utc=rec.at_utc,
                    slots=rec.slots,
                    snapshot=snap,
                    suppress_snapshot=plan.opts.view_receipt,
                    receipt_stored=True,
                    receipt_nonce=nonce,
                    live_ticket=live_ticket,
                    now_ts=now_ts,
                )

            # Keep old multi-stage receipts replayable even after the admission rule changes.
            def reject(
                code: str, slot: int | None, status: int = 422, reason: str | None = None
            ) -> BatchExecutionOutcome:
                snap = self._build_snapshot(conn, ws.id, grant=grant)
                conn.execute("ROLLBACK")
                return BatchExecutionOutcome(
                    http_status=status,
                    result="ERROR",
                    code=code,
                    current_state=ws.version,
                    error_slot=slot,
                    snapshot=snap,
                    now_ts=now_ts,
                    expect_required_by=reason,
                )

            if use_write_tx and "lp" in ws.config:
                profile = validate_profile(ws.slug, ws.config["lp"])
                try:
                    if select_primary(profile, ws.slug) is not profile:
                        return reject("UNRESOLVED", None, 409)
                except LPError as exc:
                    return reject(exc.code, None, 409)

            if (
                short is None
                and conn.execute(
                    "SELECT 1 FROM programs WHERE workspace_id=? AND grant_id=? AND run_nonce=?",
                    (ws.id, grant.id, nonce),
                ).fetchone()
            ):
                return reject("NONCE_REUSE", None, 409)
            if grant.protocol_version == "0.5" and (second := extra_stage(plan)) is not None:
                return reject("MULTIPLE_STAGES", second)
            if plan.opts.claimed_by is not None and grant.protocol_version != "0.5":
                return reject("INVALID_OPTION", None)
            required = required_by(conn, ws, grant, plan)
            reason = f"@{required.slot} {required.op}" if required else None
            if required and use_write_tx and plan.opts.expect_version is None:
                return reject("EXPECT_REQUIRED", required.slot, 409, reason)

            # Compare expect version only for a new request (§6.2 step 4)
            if plan.opts.expect_version is not None and ws.version != plan.opts.expect_version:
                snap = self._build_snapshot(conn, ws.id, grant=grant)
                conn.execute("ROLLBACK")
                return BatchExecutionOutcome(
                    http_status=409,
                    result="ERROR",
                    code="VERSION_CONFLICT",
                    expected_version=plan.opts.expect_version,
                    current_state=ws.version,
                    snapshot=snap,
                    now_ts=now_ts,
                )

            # Dry run returns typed plan after version check — no IDs, tickets, receipts, or version bump
            if plan.opts.dry_run:
                snap = self._build_snapshot(conn, ws.id, grant=grant)
                conn.execute("COMMIT")
                return BatchExecutionOutcome(
                    http_status=200,
                    result="OK",
                    code="DRY_RUN",
                    mode=plan.mode,
                    ok_count=0,
                    total_count=len(plan.ops),
                    current_state=ws.version,
                    at_utc=now_iso,
                    snapshot=snap,
                    dry_run_plan=plan,
                    claimed_by=plan.opts.claimed_by,
                    expect_required_by=reason,
                    suppress_snapshot=plan.opts.view_receipt,
                    receipt_stored=False,
                    receipt_nonce=None,
                    now_ts=now_ts,
                )

            # Execute slots (atomic vs lenient savepoints)
            slot_results: list[SlotResult] = []
            slot_values: dict[int, tuple[str, int]] = {}  # slot -> (obj_type, obj_id)
            search_terms: dict[int, str] = {}
            failed_slots: set[int] = set()
            any_changed = False
            first_error_status: int | None = None
            first_error_code: str = "ERROR"
            first_error_slot: int | None = None
            first_error_target: tuple[str, int] | None = None

            for op in plan.ops:
                if op.op == "note/search":
                    search_terms[op.slot] = str(op.args[0])
                # Check if any referenced @n slot failed/skipped in lenient mode
                dep_failed = self._find_failed_dependency(op, failed_slots)
                if dep_failed is not None:
                    failed_slots.add(op.slot)
                    slot_results.append(
                        SlotResult(
                            slot=op.slot,
                            status="SKIPPED_DEPENDENCY",
                            op=op.op,
                            meta={"source": f"@{dep_failed}"},
                        )
                    )
                    continue

                sp_name = f"sp_slot_{op.slot}"
                if plan.opts.lenient and use_write_tx:
                    conn.execute(f"SAVEPOINT {sp_name}")

                try:
                    sr, produced_ref, changed = grant.application.execute(
                        self,
                        conn,
                        ws_id=ws.id,
                        grant=grant,
                        op=op,
                        slot_values=slot_values,
                        now_ts=now_ts,
                        now_iso=now_iso,
                    )
                    if plan.opts.lenient and use_write_tx:
                        conn.execute(f"RELEASE SAVEPOINT {sp_name}")
                    slot_results.append(sr)
                    if produced_ref is not None:
                        slot_values[op.slot] = produced_ref
                    if changed:
                        any_changed = True
                except _DomainError as derr:
                    if first_error_status is None:
                        first_error_status = derr.http_status
                        first_error_code = derr.code
                        first_error_slot = op.slot
                        first_error_target = derr.error_target

                    if plan.opts.lenient:
                        if use_write_tx:
                            conn.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
                            conn.execute(f"RELEASE SAVEPOINT {sp_name}")
                        failed_slots.add(op.slot)
                        slot_results.append(
                            SlotResult(
                                slot=op.slot,
                                status="ERROR",
                                op=op.op,
                                code=derr.code,
                                target=derr.target,
                                http_status=derr.http_status,
                            )
                        )
                        continue

                    # Atomic mode: roll back entire transaction, suppress provisional IDs!
                    conn.execute("ROLLBACK")
                    # Capture clean post-rollback read snapshot for 0.5 recovery navigation
                    err_snap = self._build_snapshot(conn, ws.id, grant=grant)
                    atomic_slots: list[SlotResult] = []
                    for prev in slot_results:
                        atomic_slots.append(
                            SlotResult(
                                slot=prev.slot,
                                status="ROLLED_BACK",
                                op=prev.op,
                            )
                        )
                    atomic_slots.append(
                        SlotResult(
                            slot=op.slot,
                            status="ERROR",
                            op=op.op,
                            code=derr.code,
                            target=derr.target,
                            http_status=derr.http_status,
                        )
                    )
                    for rem in plan.ops[op.slot :]:
                        atomic_slots.append(
                            SlotResult(
                                slot=rem.slot,
                                status="NOT_RUN",
                                op=rem.op,
                            )
                        )
                    return BatchExecutionOutcome(
                        http_status=derr.http_status,
                        result="ERROR",
                        code=derr.code,
                        mode="atomic",
                        ok_count=0,
                        total_count=len(plan.ops),
                        current_state=ws.version,
                        error_slot=op.slot,
                        at_utc=now_iso,
                        slots=tuple(atomic_slots),
                        snapshot=err_snap,
                        receipt_stored=False,
                        receipt_nonce=None,
                        error_target=derr.error_target,
                        now_ts=now_ts,
                    )

            ok_count = sum(1 for sr in slot_results if sr.status == "OK")
            total_count = len(plan.ops)

            # In lenient mode, if NO slot succeeded -> rollback, return ERROR without receipt (§22.1)
            if ok_count == 0:
                conn.execute("ROLLBACK")
                err_snap = self._build_snapshot(conn, ws.id, grant=grant)
                return BatchExecutionOutcome(
                    http_status=first_error_status or 400,
                    result="ERROR",
                    code=first_error_code,
                    mode=plan.mode,
                    ok_count=0,
                    total_count=total_count,
                    current_state=ws.version,
                    error_slot=first_error_slot,
                    at_utc=now_iso,
                    slots=tuple(slot_results),
                    snapshot=err_snap,
                    receipt_stored=False,
                    receipt_nonce=None,
                    error_target=first_error_target,
                    now_ts=now_ts,
                )

            # Pure read plan: no version increment, NO receipt (§16, M06, M07, M14)!
            if not plan.is_mutating:
                outer_res = "OK" if ok_count == total_count else "PARTIAL"
                outer_code = "BATCH_EXECUTED" if ok_count == total_count else "BATCH_PARTIAL"
                snap = self._build_snapshot(conn, ws.id, grant=grant)
                conn.execute("COMMIT")
                return BatchExecutionOutcome(
                    http_status=200,
                    result=outer_res,
                    code=outer_code,
                    mode=plan.mode,
                    ok_count=ok_count,
                    total_count=total_count,
                    executed_state=None,
                    current_state=ws.version,
                    at_utc=now_iso,
                    slots=tuple(slot_results),
                    snapshot=snap,
                    suppress_snapshot=plan.opts.view_receipt,
                    receipt_stored=False,
                    receipt_nonce=None,
                    search_terms=search_terms,
                    now_ts=now_ts,
                )

            # Mutating plan succeeded (fully or partially in lenient mode):
            # Advance workspace version ONCE only if business data actually changed (§6, H10).
            executed_state = ws.version
            if any_changed:
                executed_state = ws.version + 1
                conn.execute(
                    "UPDATE workspaces SET version = ? WHERE id = ?",
                    (executed_state, ws.id),
                )

            outer_res = "OK" if ok_count == total_count else "PARTIAL"
            outer_code = "BATCH_EXECUTED" if ok_count == total_count else "BATCH_PARTIAL"
            grant_label = grant.label if "core.attribution" in grant.module_set else None
            receipt_slots_json = json.dumps(
                [sr.to_receipt_dict() for sr in slot_results],
                separators=(",", ":"),
            )
            conn.execute(
                """
                INSERT INTO receipts (
                    workspace_id, grant_id, nonce, program_sha256,
                    result, code, mode, ok_count, total_count,
                    executed_state, at_utc, slots_json, grant_label, claimed_by, history_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                          (SELECT COALESCE(MAX(history_id),0)+1 FROM receipts WHERE workspace_id=?))
                """,
                (
                    ws.id,
                    grant.id,
                    nonce,
                    digest,
                    outer_res,
                    outer_code,
                    plan.mode,
                    ok_count,
                    total_count,
                    executed_state,
                    now_iso,
                    receipt_slots_json,
                    grant_label,
                    plan.opts.claimed_by,
                    ws.id,
                ),
            )
            if short is not None:
                conn.execute(
                    "UPDATE programs SET status='EXECUTED' WHERE short=? AND grant_id=? AND run_nonce=?",
                    (short, grant.id, nonce),
                )
            conn.execute(
                "UPDATE grants SET last_used_at = ? WHERE id = ?",
                (now_iso, grant.id),
            )
            snap = self._build_snapshot(conn, ws.id, grant=grant)
            live_ticket = self._load_ticket_for_slots(conn, ws_id=ws.id, grant=grant, slots=slot_results)
            conn.execute("COMMIT")
            return BatchExecutionOutcome(
                http_status=200,
                result=outer_res,
                code=outer_code,
                grant_label=grant_label,
                claimed_by=plan.opts.claimed_by,
                mode=plan.mode,
                ok_count=ok_count,
                total_count=total_count,
                executed_state=executed_state,
                current_state=executed_state,
                at_utc=now_iso,
                slots=tuple(slot_results),
                snapshot=snap,
                suppress_snapshot=plan.opts.view_receipt,
                receipt_stored=True,
                receipt_nonce=nonce,
                live_ticket=live_ticket,
                search_terms=search_terms,
                now_ts=now_ts,
            )
        except sqlite3.OperationalError as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if _is_busy_error(exc):
                return BatchExecutionOutcome(http_status=503, result="ERROR", code="BUSY")
            raise
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    # ── Object references and ID allocation ────────────────────────────

    @staticmethod
    def _find_failed_dependency(op: Operation, failed_slots: set[int]) -> int | None:
        for arg in op.args:
            if isinstance(arg, SlotRef) and arg.slot in failed_slots:
                return arg.slot
        for val in op.kwargs.values():
            if isinstance(val, SlotRef) and val.slot in failed_slots:
                return val.slot
        return None

    @staticmethod
    def _resolve_id(val: Any, slot_values: dict[int, tuple[str, int]]) -> int:
        if isinstance(val, SlotRef):
            return slot_values[val.slot][1]
        return int(val)

    @staticmethod
    def _resolve_ref(val: Any, slot_values: dict[int, tuple[str, int]]) -> tuple[str | None, int | None]:
        if val is None:
            return None, None
        if isinstance(val, SlotRef):
            return slot_values[val.slot]
        if isinstance(val, LiteralRef):
            return val.obj_type, val.obj_id
        return None, None

    def _allocate_id(self, conn: sqlite3.Connection, ws_id: int, entity: str) -> int:
        row = conn.execute(
            "SELECT next_id FROM counters WHERE workspace_id = ? AND entity = ?",
            (ws_id, entity),
        ).fetchone()
        if row is None:
            next_id = 1
            conn.execute(
                "INSERT INTO counters (workspace_id, entity, next_id) VALUES (?, ?, 2)",
                (ws_id, entity),
            )
            return next_id
        current = int(row["next_id"])
        conn.execute(
            "UPDATE counters SET next_id = ? WHERE workspace_id = ? AND entity = ?",
            (current + 1, ws_id, entity),
        )
        return current

    def _verify_ref_exists(
        self,
        conn: sqlite3.Connection,
        ws_id: int,
        ref_type: str,
        ref_id: int,
        *,
        grant: GrantRecord | None = None,
    ) -> None:
        if grant is not None and not grant.can_see_object(ref_type, ref_id):
            raise _DomainError("NOT_FOUND", 404, target=f"{ref_type}.{ref_id}")
        table = {"note": "notes", "task": "tasks", "dd": "board_posts"}[ref_type]
        row = conn.execute(
            f"SELECT id FROM {table} WHERE workspace_id = ? AND id = ? AND deleted = 0",
            (ws_id, ref_id),
        ).fetchone()
        if row is None:
            raise _DomainError("NOT_FOUND", 404, target=f"{ref_type}.{ref_id}")

    # ── Helpers for Updating Note Revision (for H10/TARGET_CHANGED tests) ─

    def update_note_direct(self, workspace_id: int, note_id: int, new_content: str) -> bool:
        """Directly edit a note content & bump revision + workspace version (test helper)."""
        now_iso = epoch_to_iso(self.clock())
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                UPDATE notes SET content = ?, revision = revision + 1, updated_at = ?
                WHERE workspace_id = ? AND id = ? AND deleted = 0
                """,
                (new_content, now_iso, workspace_id, note_id),
            )
            if cur.rowcount > 0:
                conn.execute("UPDATE workspaces SET version = version + 1 WHERE id = ?", (workspace_id,))
            conn.execute("COMMIT")
            return cur.rowcount > 0
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # ── Snapshot & Query Builders ───────────────────────────────────────

    def _get_workspace_locked(self, conn: sqlite3.Connection, ws_id: int) -> WorkspaceRecord:
        row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (ws_id,)).fetchone()
        assert row is not None
        return self._row_to_workspace(row)

    def _query_list(
        self,
        conn: sqlite3.Connection,
        ws_id: int,
        collection: str,
        *,
        grant: GrantRecord | None = None,
        before_id: int | None = None,
        limit: int = 5,
        section: Section | None = None,
        quote_sources: tuple[int, ...] = (),
    ) -> tuple[list[Any], int | None]:
        if grant is not None and not grant.allows_collection(collection):
            return [], None

        if collection == "notes":
            if before_id is not None:
                rows = conn.execute(
                    "SELECT * FROM notes WHERE workspace_id = ? AND deleted = 0 AND id < ? ORDER BY id DESC",
                    (ws_id, before_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM notes WHERE workspace_id = ? AND deleted = 0 ORDER BY id DESC",
                    (ws_id,),
                ).fetchall()
            visible = [r for r in rows if grant is None or grant.can_see_note(int(r["id"]))]
            visible = self._section_rows(visible, section, "id")
            has_more = len(visible) > limit
            # Only the entry opts in. Keep list order and continuation cursors untouched.
            if has_more and quote_sources and limit >= 2:
                sources = [r for r in visible if r["id"] in quote_sources]
                if len(sources) == 2:
                    recent = [r for r in visible[:limit] if r["id"] not in quote_sources]
                    visible = sorted(sources + recent[: limit - 2], key=lambda r: r["id"], reverse=True)
            items = [self._row_to_note(r) for r in visible[:limit]]
            next_before = items[-1].id if (has_more and items) else None
            return items, next_before

        if collection == "tasks":
            if before_id is not None:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE workspace_id = ? AND deleted = 0 AND id < ? ORDER BY id DESC",
                    (ws_id, before_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE workspace_id = ? AND deleted = 0 ORDER BY id DESC",
                    (ws_id,),
                ).fetchall()
            visible = [r for r in rows if grant is None or grant.can_see_task(int(r["id"]))]
            visible = self._section_rows(visible, section, "id")
            has_more = len(visible) > limit
            items = [self._row_to_task(conn, r, grant) for r in visible[:limit]]
            next_before = items[-1].id if (has_more and items) else None
            return items, next_before

        if collection == "board":
            if before_id is not None:
                rows = conn.execute(
                    "SELECT * FROM board_posts WHERE workspace_id = ? AND deleted = 0 AND id < ? ORDER BY id DESC",
                    (ws_id, before_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM board_posts WHERE workspace_id = ? AND deleted = 0 ORDER BY id DESC",
                    (ws_id,),
                ).fetchall()
            visible = [r for r in rows if grant is None or grant.can_see_dd(int(r["id"]))]
            visible = self._section_rows(visible, section, "id")
            has_more = len(visible) > limit
            items = [self._row_to_board(conn, r, grant) for r in visible[:limit]]
            next_before = items[-1].id if (has_more and items) else None
            return items, next_before

        raise ValueError(f"Unknown collection {collection}")

    @staticmethod
    def _section_rows(rows: list[sqlite3.Row], section: Section | None, key: str) -> list[sqlite3.Row]:
        if not section or section.mode == "latest":
            return rows
        if section.mode == "open":
            return [r for r in rows if r["status"] == "OPEN"]
        indexed = {str(r[key]): r for r in rows}
        return [indexed[k] for k in section.ids if k in indexed]

    def _build_snapshot(
        self,
        conn: sqlite3.Connection,
        ws_id: int,
        *,
        grant: GrantRecord | None = None,
        entry: bool = False,
    ) -> WorkspaceSnapshot:
        ws = self._get_workspace_locked(conn, ws_id)
        if grant and grant.scope.app:
            result = None
            if entry:
                name = grant.application.manifest.operation
                _, op = operation_program(grant.allowed_registry(), name, grant.scope.app.inputs, stored=True)
                try:
                    result, _, _ = grant.application.execute(self, conn, ws_id=ws.id, grant=grant, op=op)
                except _DomainError as exc:
                    result = SlotResult(1, "ERROR", name, code=exc.code, http_status=exc.http_status)
            return WorkspaceSnapshot(ws, (), (), (), (), app_result=result)
        layout = grant.scope.landing if entry and grant else None

        def collection(name: str):
            section = layout.section(name) if layout else None
            if layout and not section:
                return [], None
            limit = (len(section.ids) if section.mode == "pick" else section.count) if section else 5
            sources = ()
            quote = ws.config.get("quote_config")
            if (
                name == "notes"
                and entry
                and grant
                and grant.protocol_version == "0.5"
                and not grant.scope.is_restricted
                and isinstance(quote, dict)
                and (not layout or (layout.quote and section.mode == "latest"))
            ):
                sources = (quote.get("price_note_id"), quote.get("qty_note_id"))
            return self._query_list(
                conn, ws_id, name, grant=grant, limit=limit, section=section, quote_sources=sources
            )

        notes, next_n = collection("notes")
        tasks, next_t = collection("tasks")
        board, next_b = collection("board")
        memory: tuple[MemoryRecord, ...] = ()
        has_more_memory = False
        mem_section = layout.section("memory") if layout else None
        if (not layout or mem_section) and (grant is None or grant.allows_collection("memory")):
            limit = (
                (len(mem_section.ids) if mem_section.mode == "pick" else mem_section.count)
                if mem_section
                else 10
            )
            filter_keys = (mem_section and mem_section.mode == "pick") or (
                grant and grant.scope.allowed_memory_keys is not None
            )
            mem_rows = conn.execute(
                """
                SELECT m.*
                FROM memory_revisions m
                INNER JOIN (
                    SELECT key, MAX(revision) AS max_rev
                    FROM memory_revisions
                    WHERE workspace_id = ?
                    GROUP BY key
                ) latest ON m.key = latest.key AND m.revision = latest.max_rev
                WHERE m.workspace_id = ?
                ORDER BY m.key ASC LIMIT ?
                """,
                (ws_id, ws_id, -1 if filter_keys else limit + 1),
            ).fetchall()
            visible_memory = [r for r in mem_rows if grant is None or grant.can_see_memory(str(r["key"]))]
            visible_memory = self._section_rows(visible_memory, mem_section, "key")
            has_more_memory = len(visible_memory) > limit
            memory = tuple(self._row_to_memory(r) for r in visible_memory[:limit])

        # Compute configured saved searches purely from visible notes inside this read snapshot (§11.1)
        saved_searches: list[tuple[str, tuple[NoteRecord, ...], bool]] = []
        raw_terms = ws.config.get("saved_searches") or []
        if layout and not layout.searches:
            raw_terms = []
        if raw_terms and (grant is None or (grant.allows_collection("note") and not grant.scope.partial)):
            can_search = grant is None or ("note/search" in grant.allowed_registry().op_names())
            if can_search:
                all_note_rows = conn.execute(
                    "SELECT * FROM notes WHERE workspace_id = ? AND deleted = 0 ORDER BY id DESC",
                    (ws_id,),
                ).fetchall()
                visible_notes = [
                    self._row_to_note(r)
                    for r in all_note_rows
                    if grant is None or grant.can_see_note(int(r["id"]))
                ]
                for term in raw_terms:
                    term_s = str(term)
                    needle = term_s.casefold()
                    hits: list[NoteRecord] = []
                    more = False
                    for n in visible_notes:
                        if needle in n.content.casefold():
                            if len(hits) < 5:
                                hits.append(n)
                            else:
                                more = True
                                break
                    saved_searches.append((term_s, tuple(hits), more))

        # Recheck missing preset inputs in this same transaction. The first page may
        # omit a dependency. A restricted or explicitly selected layout stays bounded.
        extra_inputs = set()
        if grant and grant.protocol_version == "0.5" and not grant.scope.is_restricted:
            available = {}
            for kind, name, more, records in (
                ("notes", "notes", next_n, notes),
                ("tasks", "tasks", next_t, tasks),
                ("dd", "board", next_b, board),
                ("memory", "memory", has_more_memory, memory),
            ):
                if more and (not layout or layout.section(name).mode == "latest"):
                    available[kind] = {str(r.key if kind == "memory" else r.id) for r in records}
            if available:
                extra_inputs = self._off_page_inputs(conn, ws, available)

        return WorkspaceSnapshot(
            workspace=ws,
            notes=tuple(notes),
            tasks=tuple(tasks),
            board=tuple(board),
            memory=memory,
            has_more_notes=next_n is not None,
            has_more_tasks=next_t is not None,
            has_more_board=next_b is not None,
            has_more_memory=has_more_memory,
            saved_searches=tuple(saved_searches),
            extra_inputs=frozenset(extra_inputs),
        )

    @staticmethod
    def _off_page_inputs(conn: sqlite3.Connection, ws: WorkspaceRecord, available: dict[str, set[str]]):
        """For unrestricted collections with overflow, resolve only the configured IDs."""
        queries = {
            "notes": "SELECT 1 FROM notes WHERE workspace_id=? AND id=? AND deleted=0",
            "tasks": "SELECT 1 FROM tasks WHERE workspace_id=? AND id=? AND deleted=0",
            "dd": "SELECT 1 FROM board_posts WHERE workspace_id=? AND id=? AND deleted=0",
            "memory": "SELECT 1 FROM memory_revisions WHERE workspace_id=? AND key=? LIMIT 1",
        }
        missing = set()
        for preset in ws.config.get("presets") or ():
            req = preset.get("requires") if isinstance(preset, dict) else None
            if isinstance(req, dict):
                for kind, present in available.items():
                    missing.update((kind, str(key)) for key in req.get(kind) or () if str(key) not in present)
        return {(kind, key) for kind, key in missing if conn.execute(queries[kind], (ws.id, key)).fetchone()}

    def _is_ref_deleted(
        self, conn: sqlite3.Connection, ws_id: int, ref_type: str | None, ref_id: int | None
    ) -> bool:
        if not ref_type or ref_id is None:
            return False
        table = {"note": "notes", "task": "tasks", "dd": "board_posts"}.get(ref_type)
        if table is None:
            return False
        row = conn.execute(
            f"SELECT deleted FROM {table} WHERE workspace_id = ? AND id = ?",
            (ws_id, ref_id),
        ).fetchone()
        return row is None or int(row["deleted"]) != 0

    @staticmethod
    def _row_to_workspace(row: sqlite3.Row) -> WorkspaceRecord:
        raw_cfg = row["config_json"] if "config_json" in row.keys() else "{}"
        try:
            cfg = json.loads(raw_cfg or "{}")
            if not isinstance(cfg, dict):
                cfg = {}
        except (TypeError, ValueError):
            cfg = {}
        return WorkspaceRecord(
            id=int(row["id"]),
            slug=str(row["slug"]),
            name=str(row["name"]),
            project=str(row["project"]),
            version=int(row["version"]),
            created_at=str(row["created_at"]),
            config=cfg,
        )

    def _row_to_grant(self, row: sqlite3.Row) -> GrantRecord:
        keys = set(row.keys())
        proto = (
            str(row["protocol_version"]) if "protocol_version" in keys and row["protocol_version"] else "0.4"
        )
        scope_raw = row["scope_json"] if "scope_json" in keys else "{}"
        scope = GrantScope.from_json(scope_raw)
        return GrantRecord(
            id=int(row["id"]),
            workspace_id=int(row["workspace_id"]),
            cap_prefix=str(row["cap_prefix"]),
            label=str(row["label"]),
            modules=normalize_modules(json.loads(row["modules_json"] or "[]")),
            revoked=bool(row["revoked"]),
            expires_at=float(row["expires_at"]) if row["expires_at"] is not None else None,
            created_at=str(row["created_at"]),
            revoked_at=row["revoked_at"],
            last_used_at=row["last_used_at"],
            protocol_version=proto,
            scope=scope,
            application=self.applications.resolve(scope.app),
        )

    @staticmethod
    def _row_to_note(row: sqlite3.Row) -> NoteRecord:
        return NoteRecord(
            id=int(row["id"]),
            content=str(row["content"]),
            revision=int(row["revision"]),
            deleted=bool(row["deleted"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def _row_to_task(
        self, conn: sqlite3.Connection, row: sqlite3.Row, grant: GrantRecord | None = None
    ) -> TaskRecord:
        ws_id = int(row["workspace_id"])
        ref_type = row["ref_type"]
        ref_id = int(row["ref_id"]) if row["ref_id"] is not None else None
        if grant and ref_id is not None and not grant.can_see_object(ref_type, ref_id):
            ref_type = ref_id = None
        return TaskRecord(
            id=int(row["id"]),
            title=str(row["title"]),
            status=str(row["status"]),
            prio=str(row["prio"]),
            due=row["due"],
            ref_type=ref_type,
            ref_id=ref_id,
            ref_deleted=self._is_ref_deleted(conn, ws_id, ref_type, ref_id),
            revision=int(row["revision"]),
            created_at=str(row["created_at"]),
            completed_at=row["completed_at"],
        )

    @staticmethod
    def _row_to_memory(row: sqlite3.Row) -> MemoryRecord:
        return MemoryRecord(
            key=str(row["key"]),
            revision=int(row["revision"]),
            content=str(row["content"]),
            created_at=str(row["created_at"]),
        )

    def _row_to_board(
        self, conn: sqlite3.Connection, row: sqlite3.Row, grant: GrantRecord | None = None
    ) -> BoardRecord:
        ws_id = int(row["workspace_id"])
        ref_type = row["ref_type"]
        ref_id = int(row["ref_id"]) if row["ref_id"] is not None else None
        if grant and ref_id is not None and not grant.can_see_object(ref_type, ref_id):
            ref_type = ref_id = None
        return BoardRecord(
            id=int(row["id"]),
            content=str(row["content"]),
            status=str(row["status"]),
            parent_id=(
                row["parent_id"]
                if row["parent_id"] is not None and (not grant or grant.can_see_dd(row["parent_id"]))
                else None
            ),
            ref_type=ref_type,
            ref_id=ref_id,
            ref_deleted=self._is_ref_deleted(conn, ws_id, ref_type, ref_id),
            created_at=str(row["created_at"]),
            claimed_at=row["claimed_at"],
            origin_directory=row["origin_directory"],
            origin_workspace=row["origin_workspace"],
            origin_type=row["origin_type"],
            origin_id=int(row["origin_id"]) if row["origin_id"] is not None else None,
            origin_revision=int(row["origin_revision"]) if row["origin_revision"] is not None else None,
        )

    @staticmethod
    def _row_to_receipt(row: sqlite3.Row) -> ReceiptRecord:
        raw_slots = json.loads(row["slots_json"] or "[]")
        return ReceiptRecord(
            workspace_id=int(row["workspace_id"]),
            grant_id=int(row["grant_id"]),
            nonce=str(row["nonce"]),
            program_sha256=str(row["program_sha256"]),
            result=str(row["result"]),
            code=str(row["code"]),
            mode=str(row["mode"]),
            ok_count=int(row["ok_count"]),
            total_count=int(row["total_count"]),
            executed_state=int(row["executed_state"]),
            at_utc=str(row["at_utc"]),
            slots=tuple(SlotResult.from_receipt_dict(s) for s in raw_slots),
            history_id=int(row["history_id"]),
            grant_label=row["grant_label"],
            claimed_by=row["claimed_by"],
        )

    # Compatibility methods for scripts and fixtures using the original Storage API.
    def seed_demo_workspace(self, slug: str = "demo") -> WorkspaceRecord:
        from pcp.applications.workspace.samples import seed_demo_workspace

        return seed_demo_workspace(self, slug)

    def seed_nordlicht_v05_workspace(
        self,
        slug: str = "nordlicht",
        *,
        initial_version: int = 5,
    ) -> WorkspaceRecord:
        from pcp.applications.workspace.samples import seed_nordlicht_v05_workspace

        return seed_nordlicht_v05_workspace(self, slug, initial_version=initial_version)
