"""Compatibility exports for the built-in NBL catalog."""

from pcp.applications.workspace.catalog import WORKSPACE_MANIFEST
from pcp.nbl.schema import OperationSpec as OperationSpec
from pcp.nbl.schema import ParamSpec as ParamSpec
from pcp.nbl.schema import Registry as Registry
from pcp.nbl.schema import registry_from_manifest

STANDARD_REGISTRY = registry_from_manifest(WORKSPACE_MANIFEST["operations"], "workspace", native=True)
STANDARD_SPECS = STANDARD_REGISTRY.all_specs()

LP_EXTENSION_SPECS = (
    OperationSpec(
        op="drop/deliver",
        module="lp.dead_drop",
        positionals=(
            ParamSpec("origin", "QUALIFIED.dd"),
            ParamSpec("revision", "INT"),
            ParamSpec("text", "TEXT"),
        ),
        returns="dd",
        access="write",
        effect="data",
        summary="Deliver a board post copy from another directory workspace idempotently",
    ),
)
LP_EXTENSION_REGISTRY = Registry(list(LP_EXTENSION_SPECS))

READER_MODULES = ("core.read",)

ALL_STANDARD_MODULES = (
    "core.read",
    "core.write",
    "nbl.batch",
    "std.note",
    "std.task",
    "std.memory",
    "std.board",
    "std.ticket",
)

ALL_BASIC_V05_MODULES = ALL_STANDARD_MODULES + ("core.next",)
READER_V05_MODULES = ("core.read", "core.next")
PARTIAL_NOTES_V05_MODULES = ("core.read", "nbl.batch", "std.note", "core.next")
