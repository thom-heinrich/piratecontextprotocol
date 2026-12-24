"""NBL operation declarations shared by all applications."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ParamSpec:
    name: str
    kind: str  # TEXT, KEY, PRIO, DATE, TICKET, INT, ID.note, ID.task, ID.dd, REF, QUALIFIED.dd


@dataclass(frozen=True)
class OperationSpec:
    op: str
    module: str
    positionals: tuple[ParamSpec, ...]
    optionals: dict[str, ParamSpec] = field(default_factory=dict)
    returns: str = "void"  # note, task, memory, dd, list, ticket, void
    access: str = "read"  # read or write
    effect: str = "none"  # none, data, ticket
    standalone: bool = False
    summary: str = ""

    @property
    def signature_text(self) -> str:
        pos = "/".join(f"<{p.kind}>" for p in self.positionals)
        opt = " ".join(f"[{k}=<{v.kind}>]" for k, v in self.optionals.items())
        base = f"{self.op}/{pos}" if pos else self.op
        return f"{base} {opt}".strip()

    @property
    def signature_v05(self) -> str:
        """Exact PCP 0.5 COMMANDS line matching operations.json and cases/wire/*."""
        role = "READ" if self.access == "read" else "WRITE"
        sig = self.op + "".join(f"/{p.kind}" for p in self.positionals)
        sig += "".join(f"[/{k}={v.kind}]" for k, v in self.optionals.items())
        return f"{role} {sig} \u2192 {self.returns}"


class Registry:
    def __init__(self, specs: list[OperationSpec]) -> None:
        self._specs: dict[str, OperationSpec] = {spec.op: spec for spec in specs}

    def get(self, op_name: str) -> OperationSpec | None:
        return self._specs.get(op_name)

    def all_specs(self) -> list[OperationSpec]:
        return list(self._specs.values())

    def op_names(self) -> tuple[str, ...]:
        return tuple(self._specs.keys())

    def filter_by_modules(
        self,
        modules: set[str],
        *,
        allowed_ops: frozenset[str] | None = None,
    ) -> "Registry":
        has_write = "core.write" in modules
        allowed = [
            spec
            for spec in self._specs.values()
            if spec.module in modules
            and (spec.access == "read" or has_write)
            and (allowed_ops is None or spec.op in allowed_ops)
        ]
        return Registry(allowed)


def registry_from_manifest(ops: list[dict], app_id: str, *, native: bool = False) -> Registry:
    """Map validated declarations to the same typed operations the NBL compiler uses."""
    specs = []
    for op in ops:
        access = op["effect"].lower()
        specs.append(
            OperationSpec(
                op=op["name"],
                module=op["module"] if native else f"app.{app_id}",
                positionals=tuple(ParamSpec(k, v) for k, v in op.get("parameters", {}).items()),
                optionals={k: ParamSpec(k, v) for k, v in op.get("optional", {}).items()} if native else {},
                returns=op["returns"] if native else "record",
                access=access,
                effect=op["mutation"] if native else ("data" if access == "write" else "none"),
                standalone=native and op.get("standalone", False),
                summary=op.get("summary", op["name"]),
            )
        )
    return Registry(specs)
