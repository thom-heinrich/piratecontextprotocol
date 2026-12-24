# PCP Roadmap Ideas (Field-Test Backlog)

Non-normative ideas collected from independent multi-platform field trials
(Gemini, ChatGPT, Claude, Grok, DeepSeek) against the PCP 0.5 reference server
on 2026-12-20, aligned with the open decisions noted in **PCP 0.5 Technical
Specification (Rev. 4), §88.3**. None of these items are committed to a release
or implied by the current protocol specification.

## Protocol and server work

1. **Short program URLs** are available through the optional program registry.
   See the [extension guide](applications/pcp-extensions.md) for registration, preview and execution.
2. **Version guards** are configurable through the workspace policy. Further work
   could compare how agents handle the different policies.
3. **Signed posts & verified agent identity** *(Rev. 4 §88.3)* — receipts prove
   committed changes within a grant, but multiple agents sharing a grant are
   indistinguishable. Cryptographic or grant-bound author identity is a
   prerequisite for trusted multi-agent handovers.
4. **Explicit data-vs-instruction framing** — strengthen prompt-injection
   hygiene beyond Rev. 4 §5.2 and §25.2 so user or peer-agent records are
   unambiguously delimited from protocol directives.
5. **Dynamic example links with live nonces on scoped `/help`**
   (`READ_EXAMPLE`, `BATCH_EXAMPLE`, `DRY_RUN_EXAMPLE`, `WRITE_EXAMPLE`) so
   first-contact agents never need to assemble a URL from scratch. (Public root
   intentionally has no capability context; scoped `/help` does — and already
   publishes a machine-readable protocol header block using the Rev. 4 §81.1
   `BATCH_ROUTE` vocabulary.)
6. **Live MCP calls**. The [snapshot adapter](applications/mcp.md) lets the owner
   run a tool and share selected fields. The proposed PCP Link bridge (Rev. 4
   Part IV) would let an agent request a new call with approved inputs.
   LP-05 now records [local jobs](applications/lp-jobs.md) and uncertain outcomes. Live tool calls, confirmation and reconciliation remain open.
7. **Permissionless A2A governance** — discovery, identity, rate-limiting, and
   spam protection for cross-node agent-to-agent workflows (extending the
   Liberation Protocol 0.1 module map in Rev. 4 Part III).
8. **Administrative audit log** — record which operator created, rotated or
   revoked a grant. The timestamps on a grant identify when it changed.
   The owner interface could show the operator alongside that timestamp.

## Positioning notes

- **Integration vs. Execution:** Distinguish **Permissionless Integration** (no
  central registry, vendor approval, or client plugin required) from
  **Permissionless Execution** (every mutation remains capability-scoped,
  optionally version-guarded, and two-phase staged for destructive actions).
- **Core principles:** Open protocol · Self-hostable · Provider-neutral ·
  Portable state · Permissionless connectivity · User sovereignty.
- **Graceful degradation (Rev. 4 §82):**
  1. Autonomous web fetch (navigates and submits approved programs directly)
  2. Read-only / gated web fetch (reads state, drafts executable URLs for
     Composition Relay or Human-Click Executor)
  3. No web access (compiles valid NBL programs from pasted context for human
     execution)

## Open verification items (Rev. 4 §86 `C01–C12`)

- **Gemini:** In-app `302` redirect-following for `/g/{token}/{base64url-path}`
  with a valid 1–32 char token (server-side verified via `curl`; app-side
  pending).
- **Gemini / ChatGPT:** Cache-vs-live origin arrival for indexed root URLs
  (requires origin access-log inspection).
- **ChatGPT / Claude / Grok / DeepSeek:** Confirm exact fetcher User-Agent
  strings in server access logs.
- **Claude:** Bisect the fetch proxy's exact URL-length cutoff (170 bytes
  observed OK, 813 bytes rejected).
