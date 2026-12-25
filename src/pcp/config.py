"""Configuration for the dual-version PCP 0.4 / 0.5 Basic + NBL 0.1 server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _norm_prefix(raw: str) -> str:
    cleaned = "/" + raw.strip("/")
    return "" if cleaned == "/" else cleaned


@dataclass(frozen=True)
class Settings:
    db_path: Path
    public_base_origin: str | None = None
    mount_prefix: str = "/0.4"
    mount_prefix_v05: str | None = None
    max_url_bytes: int = 2000
    control_url_budget: int | None = None
    max_next_actions: int = 3
    max_batch_ops: int = 10
    max_text_bytes: int = 1024
    confirm_ttl_seconds: int = 60
    lease_seconds: int = 120
    busy_timeout_ms: int = 2000
    preview_guard: bool = True
    handover_links: bool = True
    reader_replay_ttl_seconds: float = 30.0
    x_robots_tag: str = "noindex, noarchive"
    program_ttl_seconds: int = 3600
    max_registered_bytes: int = 16384
    host: str = "0.0.0.0"
    port: int = 8765

    @property
    def normalized_prefix(self) -> str:
        return _norm_prefix(self.mount_prefix)

    @property
    def normalized_prefix_v05(self) -> str:
        if self.mount_prefix_v05 is not None:
            return _norm_prefix(self.mount_prefix_v05)
        v04 = self.normalized_prefix
        if v04.endswith("/0.4"):
            return v04[:-4] + "/0.5"
        if v04:
            return f"{v04}/0.5"
        return "/0.5"

    def prefix_for_version(self, protocol_version: str) -> str:
        if protocol_version == "0.5":
            return self.normalized_prefix_v05
        return self.normalized_prefix

    @property
    def effective_control_url_budget(self) -> int:
        if self.control_url_budget is not None:
            return min(self.control_url_budget, self.max_url_bytes)
        return self.max_url_bytes

    @classmethod
    def from_env(cls) -> "Settings":
        db_raw = os.environ.get("PCP_DB_PATH", "./pcp.db").strip()
        origin_raw = os.environ.get("PCP_PUBLIC_ORIGIN", "").strip().rstrip("/")
        prefix_raw = os.environ.get("PCP_MOUNT_PREFIX", "/0.4").strip()
        prefix_v05_raw = os.environ.get("PCP_MOUNT_PREFIX_V05", "").strip()
        ctrl_budget_raw = os.environ.get("PCP_CONTROL_URL_BUDGET", "").strip()
        preview_raw = os.environ.get("PCP_PREVIEW_GUARD", "1").strip().lower()
        handover_raw = os.environ.get("PCP_HANDOVER_LINKS", "1").strip().lower()
        replay_ttl_raw = os.environ.get("PCP_READER_REPLAY_TTL", "30").strip()
        x_robots_raw = os.environ.get("PCP_X_ROBOTS_TAG", "noindex, noarchive").strip()
        return cls(
            db_path=Path(db_raw),
            public_base_origin=origin_raw or None,
            mount_prefix=prefix_raw or "/0.4",
            mount_prefix_v05=prefix_v05_raw or None,
            max_url_bytes=max(256, int(os.environ.get("PCP_MAX_URL_BYTES", "2000"))),
            control_url_budget=int(ctrl_budget_raw) if ctrl_budget_raw.isdigit() else None,
            max_next_actions=max(1, min(5, int(os.environ.get("PCP_MAX_NEXT_ACTIONS", "3")))),
            max_batch_ops=max(1, min(100, int(os.environ.get("PCP_MAX_BATCH_OPS", "10")))),
            max_text_bytes=max(64, int(os.environ.get("PCP_MAX_TEXT_BYTES", "1024"))),
            confirm_ttl_seconds=max(1, int(os.environ.get("PCP_CONFIRM_TTL", "60"))),
            lease_seconds=max(1, int(os.environ.get("PCP_LEASE_SECONDS", "120"))),
            busy_timeout_ms=max(10, int(os.environ.get("PCP_BUSY_TIMEOUT_MS", "2000"))),
            preview_guard=preview_raw in {"1", "true", "yes", "on"},
            handover_links=handover_raw in {"1", "true", "yes", "on"},
            reader_replay_ttl_seconds=max(0.0, float(replay_ttl_raw or "30")),
            x_robots_tag=x_robots_raw,
            program_ttl_seconds=max(1, int(os.environ.get("PCP_PROGRAM_TTL", "3600"))),
            max_registered_bytes=max(1, int(os.environ.get("PCP_MAX_REGISTERED_BYTES", "16384"))),
            host=os.environ.get("PCP_HOST", "0.0.0.0").strip() or "0.0.0.0",
            port=int(os.environ.get("PCP_PORT", "8765")),
        )
