"""Opt-in LP 0.1 discovery and federation (Rev. 4 §§25–26).

Contacts are operator-provided read grants. The wire representation contains
only public metadata. Neither user input nor a peer response supplies a URL.
"""

from __future__ import annotations

import http.client
import json
import os
import re
from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

DISCOVERY = "lp.discovery"
FEDERATION = "lp.federation"
DEAD_DROP = "lp.dead_drop"
SERVICES = "lp.services"
# Kept for Python callers of the pre-release LP-05 implementation.
JOBS = SERVICES


def normalize_modules(modules):
    """Preserve previously issued LP-05 grants while advertising the Rev. 4 name."""
    return tuple(dict.fromkeys(SERVICES if m == "lp.jobs" else m for m in modules))


NAME = r"[a-z][a-z0-9_-]{0,62}"
OBJECT = r"(note|task|dd)\.([1-9][0-9]{0,18})"
ID = Annotated[str, Field(pattern=f"^{NAME}$")]
Epoch = Annotated[int, Field(gt=0)]
Role = Literal["primary", "replica"]
REFERENCE = re.compile(rf"(?:(?P<workspace>{NAME}):)?{OBJECT}")
QUALIFIED_REF = re.compile(rf"^(?P<workspace>{NAME}):(?P<type>note|task|dd)\.(?P<id>[1-9][0-9]{{0,18}})$")


class LPError(Exception):
    def __init__(self, code="UNRESOLVED"):
        if code not in {"UNRESOLVED", "AUTHORITY_CONFLICT"}:
            raise ValueError("Invalid LP diagnostic")
        super().__init__(code)
        self.code = code


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Service(Model):
    name: ID
    description: str = Field(min_length=1, max_length=240)
    version: str | None = Field(default=None, min_length=1, max_length=64)
    output_schema: dict | None = None
    attributes: dict[ID, str | int | bool] = Field(default_factory=dict, max_length=16)


class Identity(Model):
    workspace: ID
    node: ID
    epoch: Epoch
    role: Role


class Contact(Identity):
    entry: str | None = Field(default=None, repr=False)

    @field_validator("entry")
    @classmethod
    def validate_entry(cls, value):
        if value is not None:
            endpoint(value)
        return value


class Profile(Identity):
    directory: str = Field(min_length=1, max_length=200, pattern=r"^[a-zA-Z0-9:/_.-]+$")
    services: list[Service] = Field(default_factory=list, max_length=16)
    contacts: list[Contact] = Field(default_factory=list, max_length=16)


class Record(Identity):
    directory: str
    state: int = Field(ge=0)
    seen_at: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
    pcp: Literal["0.5"] = "0.5"
    lp: Literal["0.1"] = "0.1"
    modules: list[str] = Field(max_length=32)
    services: list[Service] = Field(default_factory=list, max_length=16)

    @field_validator("modules")
    @classmethod
    def validate_modules(cls, modules):
        if (
            DISCOVERY not in modules
            or "core.read" not in modules
            or any(not re.fullmatch(r"[a-z0-9_.-]+", m) for m in modules)
        ):
            raise ValueError("Invalid modules")
        return modules

    def rows(self):
        return [
            f"DIRECTORY: {self.directory}",
            f"WORKSPACE: {self.workspace} | NODE: {self.node} | EPOCH: {self.epoch}",
            f"ROLE: {self.role} | STATE: v{self.state} | PCP: {self.pcp} | LP: {self.lp}",
            f"MODULES: {' '.join(self.modules)}",
            f"SEEN_AT: {self.seen_at}",
            *["SERVICE: " + s.model_dump_json(exclude_none=True) for s in self.services],
        ]


class ObjectView(Model):
    type: Literal["note", "task", "dd"]
    id: int = Field(gt=0, le=2**63 - 1)
    revision: int = Field(gt=0)
    text: str
    status: str | None = None

    def rows(self):
        return [
            f"TYPE: {self.type} | ID: {self.id} | REVISION: {self.revision}",
            "OBJECT: " + self.model_dump_json(),
        ]


def endpoint(entry):
    url = urlsplit(entry)
    if (
        not entry.isascii()
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or not re.fullmatch(r"/(?:[a-zA-Z0-9_-]+/)*0\.5/[a-zA-Z0-9_-]{22}", url.path)
        or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", url.netloc)
        or url.port == 0
        or url.geturl() != entry
    ):
        raise ValueError("Expected an absolute PCP 0.5 entry URL")
    if url.scheme != "https" and not (
        url.scheme == "http" and url.netloc in os.getenv("PCP_LP_HTTP_HOSTS", "").split(",")
    ):
        raise ValueError("Use HTTPS or explicitly opt in to an internal test host")
    return url


def validate_profile(slug, config):
    profile = Profile.model_validate(config)
    if profile.workspace != slug:
        raise ValueError("LP workspace must match its slug")
    from pcp.nbl.compiler import NAME_RE

    job_names = [s.name for s in profile.services if s.version is not None]
    if len(set(job_names)) != len(job_names) or any(not NAME_RE.fullmatch(k) for k in job_names):
        raise ValueError("Versioned service names must be distinct NBL keys")
    names = {}
    for member in (profile, *profile.contacts):
        if names.setdefault(member.node, member.workspace) != member.workspace:
            raise ValueError("A node ID cannot name two different workspaces")
    return profile


def node_record(profile, version, modules, now):
    from pcp.storage import epoch_to_iso

    return Record(
        **profile.model_dump(exclude={"contacts"}),
        state=version,
        modules=list(modules),
        seen_at=epoch_to_iso(now),
    )


def rows_from_markdown(body):
    """Only parse the first PCP evidence fence. No commands or links are followed."""
    match = re.search(r"^(\x60{3,})text\n", body, re.M)
    if not match:
        raise ValueError("Missing evidence")
    rows, end, _ = body[match.end() :].partition("\n" + match[1] + "\n")
    if not end:
        raise ValueError("Incomplete evidence")
    return rows.split("\n")


def fetch(entry, path):
    """Bounded GET to a pinned destination. Never forward cookies, user headers or source grants."""
    url = endpoint(entry)
    transport = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = transport(url.hostname, url.port, timeout=2)
    try:
        conn.request(
            "GET",
            url.path + path,
            headers={"Accept": "text/markdown", "User-Agent": "PCP-LP/0.1", "Cache-Control": "no-cache"},
        )
        reply = conn.getresponse()
        if reply.status != 200 or reply.headers.get_content_type() != "text/markdown":
            raise ValueError("Unavailable destination")
        body = reply.read(131073)
        if len(body) > 131072:
            raise ValueError("Oversized response")
        return rows_from_markdown(body.decode("utf-8"))
    finally:
        conn.close()


@dataclass(frozen=True)
class Resolution:
    record: Record
    object: ObjectView | None = None


def select_primary(profile: Profile, workspace: str):
    candidates = [c for c in (profile, *profile.contacts) if c.workspace == workspace]
    if not candidates:
        raise LPError()
    epoch = max(c.epoch for c in candidates)
    choices = [c for c in candidates if c.epoch == epoch and c.role == "primary"]
    if len(choices) > 1:
        raise LPError("AUTHORITY_CONFLICT")
    if not choices:
        raise LPError()
    return choices[0]


class Directory:
    """One local grant's view. Every resolution is direct and verifies the current primary."""

    def __init__(self, profile, local):
        self.profile = profile
        self.local = local

    def members(self):
        return sorted({self.local.workspace, *(c.workspace for c in self.profile.contacts)})

    def primary(self, workspace):
        chosen = select_primary(self.profile, workspace)
        return self.local if chosen is self.profile else chosen

    def _read(self, contact, path):
        if not contact.entry:
            raise LPError()
        try:
            rows = fetch(contact.entry, path)
            if not rows or not rows[0].startswith("LP_RECORD: "):
                raise ValueError
            record = Record.model_validate_json(rows[0][len("LP_RECORD: ") :])
            if (
                record.directory != self.local.directory
                or record.workspace != contact.workspace
                or record.node != contact.node
                or record.epoch != contact.epoch
                or record.role != "primary"
                or "core.write" in record.modules
            ):
                raise ValueError
            return record, rows[1:]
        except (ValueError, OSError, http.client.HTTPException, RecursionError):
            raise LPError() from None

    def resolve(self, workspace):
        contact = self.primary(workspace)
        if contact is self.local:
            return self.local
        return self._read(contact, "/lp/node")[0]

    def export(self, workspace):
        """Read a remote application landing view with its own destination grant."""
        contact = self.primary(workspace)
        if contact is self.local:
            raise LPError()
        self._read(contact, "/lp/node")
        record, rows = self._read(contact, "")
        data = {}
        try:
            for row in rows:
                key, sep, text = row.partition(" | ")
                if not sep or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", key) or key in data:
                    raise ValueError
                data[key] = json.loads(text)
        except (ValueError, RecursionError):
            raise LPError() from None
        return record, data

    def resolve_object(self, workspace, kind, number, read_local):
        if kind not in {"note", "task", "dd"} or not 1 <= number <= 2**63 - 1:
            raise LPError()
        # A bare object reference never takes the federation path, even after a move.
        contact = self.local if workspace is None else self.primary(workspace)
        if contact is self.local:
            obj = read_local(kind, number)
            if obj is None:
                raise LPError()
            return Resolution(self.local, obj)
        self._read(contact, "/lp/node")
        record, rows = self._read(contact, f"/lp/record/{kind}.{number}")
        try:
            objects = [
                ObjectView.model_validate_json(line[8:]) for line in rows if line.startswith("OBJECT: ")
            ]
            if len(objects) != 1 or objects[0].type != kind or objects[0].id != number:
                raise ValueError
        except ValueError:
            raise LPError() from None
        return Resolution(record, objects[0])


def directory_for(ws, grant, now):
    profile = validate_profile(ws.slug, ws.config["lp"])
    return Directory(profile, node_record(profile, ws.version, grant.modules, now))
