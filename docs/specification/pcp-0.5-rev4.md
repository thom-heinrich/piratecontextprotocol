# Pirate Context Protocol 0.5

Integrated technical specification · Revision 4 · 20 December 2026

By [Thom Heinrich](https://thomheinrich.com/) · [Download the specification (PDF)](https://pcp.cx/try/PCP-0.5-Technical-Specification-Rev4-Thom-Heinrich.pdf) · [GitHub](https://github.com/thom-heinrich/piratecontextprotocol)

PCP 0.5 / NBL 0.1 / LP 0.1 / PCP Link 0.1

Online edition with reference-server clarifications for 0.5.3, 22 December 2026. These notes describe the interoperability choices of the reference profile. The [original PDF](https://pcp.cx/try/PCP-0.5-Technical-Specification-Rev4.pdf) and [implementation archive](https://pcp.cx/try/PCP-0.5-Implementation-Rev4.zip) preserve the 20 December edition and its original fixtures.

## 1. Overview

PCP lets a user share a scoped workspace with an agent through an HTTPS address. An entry can answer a question in one read. A client with more tools can select an action, propose a batch or verify a committed change. Revision 4 defines how these workflows share one execution contract across different web clients.

Start with §9 for Basic and §18 for dispatch. Read §§78–82 for optional agent compatibility. The archive includes synthetic examples and the acceptance inventory. Run the offline checks in §74.

# Overview · Architecture and conformance · §2

## 2. Architecture and conformance

The core defines execution and authority. Optional client views change presentation. Advertise only enabled operations and modules. A reader profile, a rendered view and a client test level describe different things.

### 2.1 Responsibilities

| Layer | Owns | Can be omitted |
|---|---|---|
| PCP 0.5 | Addressing, capabilities, reads, scoped actions, replay, receipts and the optional execution binding | All application modules on a read-only node |
| NBL 0.1 | Grammar, types, validation, dependencies, directives and execution results | HTTP, URL prefixes, a live database and network discovery in a standalone parser |
| Standard Library | Optional operations over notes, tasks, memory, board posts and tickets | Any unadvertised group or operation |
| LP 0.1 | Discovery, scoped references, handoffs, work ownership, jobs, replication and portability | Every module outside the advertised dependency set |
| Link 0.1 | Local MCP binding, grant projection, relay frames, rendering and delivery | A public gateway in Direct mode, plus either user interface |

### 2.2 Implementation profiles

| Profile | Minimum observable behavior |
|---|---|
| Reader | Retrieve a self-contained entry, inspect help and refresh a view. No program parser or queue is required. |
| Basic 0.5 | Serve core.next, the local NBL binding, scoped snapshots, the Standard Library and recovery. See §9. |
| Local NBL runtime | Accept program bytes plus a registry, produce a typed plan, then execute with a supplied store. No origin is required. |
| PCP with NBL | Bind a plan to a workspace, issue a receipt for a committed write and recover that receipt after a lost response. |
| Federated node | Announce LP and its specific modules. Use the authority that owns each record and expose separate outcomes for each commitment. |

### 2.3 Reading and versioning

MUST indicates a requirement for the named profile. SHOULD marks a recommendation. MAY denotes an option. A consumer chooses a supported version of each layer independently. Unknown optional modules can be ignored. A missing required module or an unsupported version stops the dependent operation before any effect.

PCP Core (§§3–18) defines the normative Basic binding. §§19–33 cover NBL and LP. Link 0.1 in §§34–61 keeps its 0.4 binding, including the original query and rendering rules. §§62–77 retain earlier evidence and verification. LOCKET is the first intended application. No central registry is required.

The optional Agent Compatibility profile is in §§78–82. §83 describes one reference server. §§84–86 define further tests. The dated observations in §§87–88 confer no product certification.

# Part I · Pirate Context Protocol 0.5 · §§3–18

## 3. Entry and capability advertisement

An opaque HTTPS address selects a workspace through an active grant. Its first page shows the current version, UTC time, recent decisions, citations, pending work and schema access. A separate public root may offer the §81 quickstart without a grant or private data.

### 3.1 Minimal read profile

```text
PCP: 0.5
MODULES: core.read
STATE: v42 | UTC: 2026-12-20T09:00:00Z
DECISION: Approve 500 copies at EUR 16 each. Source: note.17
OPEN: Update the quote. Source: task.42
```

The entry MUST include HELP and REFRESH controls, omitted here. Use absolute links in C and operation tokens in R (§78). An object ID can cite a snapshot. Use only actions the grant offers.

### 3.2 Extended profile

```text
PCP: 0.5 | NBL: 0.1 | LP: 0.1
MODULES: core.read core.write nbl.batch std.note std.task std.memory core.next
MODULES: std.board std.ticket lp.discovery lp.federation lp.dead_drop
LIMITS: max_url_bytes=2000 max_batch_ops=10 max_text_bytes=1024
LIMITS: confirm_ttl=60
```

MODULES is a space-separated set, merged across lines. Names are case-sensitive. LIMITS carries space-separated key=value pairs. Conflicting declarations invalidate the affected profile. Help MUST list enabled routes, exact operation signatures, result types and effects. A module name identifies a vocabulary. Only listed operations are callable.

The reader requires core.read. Basic adds core.next and nbl.batch. Mutations require core.write and the specific enabled operation. A reduced grant exposes only its permitted subset. The full Basic grant exposes all §21 operations.

### 3.3 Authority

1. Anyone who holds an active opaque capability URL can access its permitted workspace view.
2. A destructive operation requires two GET requests. Stage it first, then confirm it before the ticket expires.

The same agent can take both steps. A ticket sets a deadline. Neither a ticket nor an HTTP request proves human consent. A mutating GET conflicts with RFC 9110 §9.2.1. An unrecognized prefetch can trigger the first write. Nonces prevent a second commit of the same request. Treat private URLs and their encodings as secrets in histories, logs and conversations. [1, 2]

## 4. Routes and read freshness

B denotes the configured HTTPS address ending at the capability. Braces mark substitutions and brackets mark optional components. All application requests use GET. The entry and help are required. Collections, objects, receipts and batches depend on the advertised profile.

```text
B = https://node.example/pcp/0.5/{cap}
GET B
GET B/help
GET B/list/{notes|tasks|board}[/before/{id}]
GET B/read/{note|task|dd}/{id}
GET B/receipt/{nonce}
GET B/n/{nonce}/b/{program}
GET B/n/{nonce}/batch/{program}
```

Outside B, `GET /` may serve the public quickstart. Optional `GET /g/{token}/{base64url-path}` handles handover (§79). The reference host also serves `GET /probe` for static diagnostics outside PCP. These routes grant no access by themselves.

**Reference 0.5.3.** In an otherwise matching direct read or list route, object IDs and before cursors use canonical decimal digits from 1 to 9223372036854775807. Zero, a leading zero, a sign or overflow gives HTTP 400 `INVALID_REQUEST`. A syntactically valid but absent or hidden object gives HTTP 404 `NOT_FOUND`. Unknown routes remain 404.

### 4.1 Distinct identifiers

| Field | Generation and meaning |
|---|---|
| `cap` | The node encodes 16 random bytes as 22 unpadded Base64url characters. This value confers access. All addresses in this paper are synthetic. [3, 4] |
| `nonce` | A batch identifier. Accept any 16 characters matching `[A-Za-z0-9_-]{16}`. Issuance by the server is optional. A committed write binds its nonce to one exact program. |
| `seed` | A read identifier with the same syntax. A seed creates a distinct read address. It never binds a batch, consumes a nonce or creates a receipt. |

When writes are enabled, offer three distinct nonce suggestions on entry, help and successful batch or receipt views. Use 12 random bytes per suggestion. A client may supply its own. Suggestions reserve nothing. A retry preserves the nonce and program.

### 4.2 Read addresses

Every available read route also accepts one `/s/{seed}` after B, including the entry itself. The rest must match the complete read route. Reject nested seeds, trailing slashes and seeded batches. A receipt lookup still checks its grant and final nonce. A seed can equal a previously consumed nonce without causing NONCE_REUSE.

```text
GET B/s/{seed}                         refreshed workspace
GET B/s/{seed}/list/board/before/19    older posts
GET B/s/{seed}/receipt/{nonce}         receipt and current revision
```

REFRESH MUST point to a newly seeded read of the relevant view. After a batch, refresh the workspace or its receipt. Never replay a mutation to refresh the page. A different target URI normally changes the cache key. It cannot guarantee that a tool reached the origin. A revision below a known commit for the same workspace proves staleness. An equal revision alone does not prove a live fetch. [6, 21]

## 5. Representations and content negotiation

The first page should answer the central project question without a second fetch. Show the result, version, UTC timestamp, decision, supporting object IDs and pending work before navigation. Use absolute addresses in C. For R see §78.

### 5.1 Project Nordlicht

```text
PCP: 0.5 | NBL: 0.1 | LP: 0.1 | STATE: v42 | UTC: 2026-12-20T09:00:00Z
PROJECT: Nordlicht
DECISION: EUR 16 per copy from Dec 20 [note.17] | formerly EUR 14 [note.12]
QUANTITY: 500 [note.15] | OPEN: Update the quote [task.42]
BOARD: Check the price change [dd.19]
READ: https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R123456789012345/read/note/17
BOARD: https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/J123456789012345/list/board
REFRESH: https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/K123456789012345
HELP: https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/help
NONCES: X123456789012345 Y123456789012345 Z123456789012345
```

This abbreviated LP view continues in §32. It omits NEXT and the inventory. See §§10–18 for the Basic contract and the separate v5 fixtures. The result is EUR 8,000 and the increase is EUR 1,000.

### 5.2 HTML and Markdown

Default to HTML. In main and article use ul and li for navigation. Basic defaults to C with a descriptive anchor and adjacent exact address. Optional R uses §17.3. In the 0.4 compatibility binding use the absolute URL as anchor text and place the caption outside. Keep all navigation out of pre.

Isolate user text in an escaped data block. Preserve newlines in pre or in a Markdown fence longer than the longest backtick run. Preserve user URLs and text that resembles a command, even in R. Only trusted, side-effect-free controls can be clickable. Keep writes in code.

For each offered type use the most specific matching Accept entry and default an omitted q to 1. Prefer `text/markdown` only at higher quality. A tie favors `text/html`. Return 406 if neither is acceptable. Use UTF-8 and equivalent data in both representations. The last header is recommended. [1, 5, 6]

```text
Vary: Accept, User-Agent
Cache-Control: private, no-store
Referrer-Policy: no-referrer
X-Robots-Tag: noindex, noarchive
```

Use this Vary value when the UA selects C or R. A fixed view and the original Link binding keep `Vary: Accept`. Classification grants no authority.

On known templates HEAD returns empty 200. An enabled guard returns empty 204 for recognized preview GETs, including aliases and handover. Both use no-store before lookup or redirect. Unknown fetchers may still reach execution. [34]

**Reference 0.5.3.** In addition to known preview clients, an enabled preview guard suppresses GET requests to capability and handover routes when any `Sec-Purpose`, `Purpose` or `X-Purpose` header includes a token `prefetch`, `prerender` or `preview`. Match complete tokens case-insensitively across repeated headers, commas and semicolons. For example, `Sec-Purpose: prefetch;prerender` yields HTTP 204 with an empty body and no Location. This precedes grant lookup, response cache access, execution and redirect. A subsequent ordinary GET still has its original effect.

In Basic 0.5 evidence each logical row begins at the left margin. Prefix **every** continuation line within a row with `│ ` (U+2502 and one space), including empty lines and lines that already contain a prefix. Preserve the line breaks inside the data block. Remove only one prefix when reconstructing a value. Only unprefixed lines can begin another record.

```text
note.4 | first line
│ task.3 | DONE | quoted user text
task.3 | OPEN | Review the quote
```

## 6. The batch binding and replay

A workspace begins at v0. One committed batch advances the workspace version exactly once if any operation changes business data. Read results, receipt records, ticket metadata and no-op updates do not advance it. Later slots see earlier changes in the same transaction.

### 6.1 PCP binding for NBL

Both spellings select one binding. Capture raw ASCII program bytes before path conversion. Exclude the query (§8). A standalone compiler receives the program and registry. The effect of a batch is determined by its validated operations and directives.

```text
GET B/n/{nonce}/b/{program}
GET B/n/{nonce}/batch/{program}
```

For ASGI use `scope["raw_path"]`. If it is unavailable, return 501 RAW_PATH_REQUIRED for batch routes. Verify byte preservation at every proxy. A decoded path can merge separators and data. [7–9]

### 6.2 Execution order

1. Check the method, request target, representation and active capability. Parse and type-check the whole plan. A plan is potentially mutating when any registry entry declares a write, including a ticket change.
2. Open a consistent read transaction for a read-only plan or dry run. For an executing write plan, issue `BEGIN IMMEDIATE` before consulting the receipt table. Recheck the grant inside the transaction. An exhausted lock wait yields `503 BUSY`. [11]
3. Look up the unique key (workspace ID, grant ID, nonce). Compare SHA-256 of the exact ASCII program bytes with the stored digest. An equal digest replays the receipt as `ALREADY_APPLIED`. A different digest gives `409 NONCE_REUSE`. The `/b/` and `/batch/` aliases are outside the digest.
4. Only for a new request, compare expect to the workspace version. On success a dry run can now return its plan. A pure read evaluates against the current snapshot. Neither creates a receipt. A consumed write nonce remains bound even if the new batch is read-only.
5. Execute slots in order. Commit the workspace changes, version and receipt in one transaction. Emit success only after commit. A retry after a lost response retrieves the recorded result if the commit succeeded. Retain the binding for the lifetime of the grant. [12]

### 6.3 Consequences for clients

Nonces have no time-based expiry. The ticket window `confirm_ttl` applies only to `ticket/confirm` and `ticket/cancel`. Executing writes and their retries MUST bypass the response cache (§80).

A new intent needs a new nonce. Reordering keys or changing `%2F` to `%2f` changes the byte string even when the parsed plan is equivalent. Preserve the original program for a retry. The read path `B/s/{seed}` never participates in this comparison. Rebuild NEXT from current data even on replay.

Splitting a batch creates separate transactions. Give each part a distinct nonce. Slot numbers restart at 1. Wait for a prior receipt before referring to its IDs. Two concurrent writes that both expect v42 can conflict.

## 7. Tickets and receipt recovery

A destructive operation requires two distinct requests. A ticket identifies the particular change proposed in the first request. A nonce identifies one request for replay purposes. The original authority, object revision and deadline remain binding during confirmation.

### 7.1 Ticket lifecycle

`note/stage_delete` issues an opaque ticket bound to the workspace, internal grant ID, target ID and revision. Show the proposed deletion and its expiry. Staging leaves the note visible. The test profile sets `confirm_ttl=60` seconds from issue on the node’s UTC clock. This deadline applies only to a new confirm or cancel.

A separate batch contains `ticket/confirm` or `ticket/cancel` as its sole operation. Directives other than lenient are allowed. The ticket is a literal value. No slot can supply it. A retry of stage returns the original ticket and deadline.

Check the binding, terminal status, expiry and target revision in that order. Sample time after acquiring the write lock. Require a STAGED ticket and `now < expires_at`. In this profile the ticket expires at exactly 60 seconds.

Confirm marks the note deleted and the ticket USED in the same commit as the version and receipt. Cancel sets CANCELLED and leaves the version unchanged. A retry with the original confirm nonce returns its receipt even after expiry. A new request with a consumed ticket fails.

| Decision under the writer lock | Result for a new request |
|---|---|
| Missing ticket or different workspace or grant | 404 NOT_FOUND |
| Already consumed or cancelled | 409 TICKET_USED or TICKET_CANCELLED |
| STAGED with now at or beyond the deadline | 410 TICKET_EXPIRED |
| Target revision changed or target no longer active | 409 TARGET_CHANGED |
| All conditions satisfied | Commit exactly one transition with the receipt |

### 7.2 Receipt fields

A receipt records RESULT, CODE, MODE, the OK count and total, the original AT timestamp, EXECUTED_STATE and each slot outcome. The response adds CURRENT_STATE and, unless suppressed, a current snapshot. Use the same read view for both. Keep private user text out of stored control lines.

On an exact replay, use ALREADY_APPLIED and preserve ORIGINAL_CODE, including a partial outcome. Recheck access before exposing a receipt. Do not extend the life of a staged ticket, return deleted text or generate new IDs. Reads and simulations create no receipt. Gate its link as in §16.

If the write response disappears, read `B/receipt/{nonce}`. A missing receipt may mean the original request is in flight. Preserve the request bytes if a retry is necessary. A new nonce represents new intent.

## 8. HTTP status and error visibility

Use the configured HTTPS origin. Reject request bodies. Allow GET and HEAD only (405 otherwise). Fragments stay at the client. The capability dispatcher never redirects.

Ignore the query, including a bare query marker, before PCP processing. It MUST NOT affect routing, nonce validation, the digest, caching or execution. Preserve encoded path data such as `%3F`. Apply the 2,000-byte PCP limit to the ASCII origin plus raw path. An intermediary may separately limit the complete incoming URI. See §17.2 for short controls. [1, 16]

### 8.1 Response policy

Keep the HTTP status for each error. Supply a short diagnostic when possible. A missing body alone cannot establish success. [1, 16]

| HTTP status | Meaning and client response |
|---|---|
| 200 | Read view, receipt, dry run or committed outcome. Inspect RESULT, CODE and every slot. A partial batch can have HTTP 200. |
| 204 | A recognized preview was suppressed. Empty response, no operation. |
| 302 | Only an accepted handover (§79). The target has its own outcome. |
| 400, 422 | Malformed request or invalid plan. Report the first cause and the slot when known. Correct the plan before resubmission. |
| 404 | Unknown route, inactive grant, missing target or absent receipt. Do not expose private state for an invalid grant. |
| 405, 406 | Unsupported method or no acceptable representation. For 405 include `Allow: GET, HEAD`. |
| 409, 410 | Conflict or expired ticket. Read the current object before making a new decision. |
| 414, 501 | URL exceeds the budget or raw request bytes are unavailable. No batch execution. |
| 500, 503 | Internal failure or busy store. If the outcome is uncertain, check the receipt before taking further action. |

### 8.2 Diagnostic records

```text
RESULT: ERROR | CODE: BAD_REF | SLOT: 2 | CURRENT_STATE: v42
RESULT: ERROR | CODE: VERSION_CONFLICT | EXPECTED: v42 | CURRENT_STATE: v43
RESULT: ERROR | CODE: TICKET_EXPIRED | SLOT: 1 | CURRENT_STATE: v43
```

Use SLOT only when an operation is identifiable. Include CURRENT_STATE when an authorized consistent read is available. If an atomic execution aborts, its first causal error determines the HTTP status. A committed partial result keeps its individual slot errors.

### 8.3 Loss of the response

A tool can replace a remote HTTP error with a tool-specific failure. Record the observed result as UNKNOWN if the outcome cannot be established. A missing receipt is inconclusive while the request might still be running. Never turn uncertainty into a new write with a different nonce.

## 9. Basic server scope and migration

The target of this revision is a PCP 0.5 Basic node. It serves a complete local workspace through HTTP, exposes the Standard Library under NBL 0.1 and computes usable actions with every authorized response. A reader that sees only the first page should be able to answer common questions. A reader able to follow links should be able to select standard operations without constructing addresses.

### 9.1 What to ship together

| Component | Required for this build |
|---|---|
| HTTP core | §§3–8. Mount the versioned entry, help, lists, object reads, seeded reads, receipt reads and both batch aliases. Preserve raw bytes before routing. |
| Hypermedia | §§10–18. Advertise core.next. Include scoped coverage, NEXT, the full permitted index on entry and help, and concrete alternatives in MORE. |
| Language and state | §§19–24. Support all 15 operations on the full test grant. Access may reduce that set. One transaction engine serves reads, previews, mutations and recovery. |
| Verification | §§63–74. Execute the offline fixtures first. Then verify a running node directly and through its actual proxy path. Grade reader experiments separately. |

Basic does not require discovery, federation, an MCP server, a hosted relay, desktop approval or a background worker. Parts III and IV specify independent additions. The boundary matters when the existing server already implements the 0.4 core.

### 9.2 Version ownership

1. Keep the existing 0.4 listener, grant records, active tickets, stored programs and receipts readable under their original contract. Bind the new route to `/pcp/0.5/{cap}` in this release. Mint an independent grant ID and capability. Never redirect a request between versions.
2. Share a workspace version and one writer lock if both versions serve the same data. The internal grant identity MUST distinguish versions. Never copy a pending operation to a new grant to retry it. Resolve the original intent on its original route.
3. Start with a synthetic workspace. Compare projections under equivalent permissions before enabling writes. A rollback disables issuance on 0.5, preserves its recovery records and reconciles in-flight operations before retiring those routes.

Revision 4 retains §§1–77 and existing case IDs. The Basic query rule changes admission, including for previously rejected writes with tracking suffixes. Review old links before rollout. Link 0.1 still uses §40. Test the enabled compatibility features separately (§§84–86).

## 10. A single response model

A renderer receives one immutable authorized view. The host resolves the grant, reads the registry revision, captures record versions and projects all fields visible to this request. A pure read uses one consistent database snapshot. Rendering a page cannot invoke an external tool or create business state.

### 10.1 Required order for core.next

| Position | Content and presence |
|---|---|
| 1 · Outcome | A title and compact metadata. For an operation, put RESULT, CODE, version information and slot outcomes before suggestions. Explain a failing slot where available. |
| 2 · Evidence | The relevant answer and its source IDs, visible object data and scoped coverage. Honor opt/view/receipt. A receipt-only request retains outcomes and requested first-run data, without an extra workspace snapshot. |
| 3 · NEXT | The highest-ranked eligible controls. Use the actual state and returned objects. If no control is eligible, omit the empty section. |
| 4 · COMMANDS | On entry and help, enumerate every operation exposed by this grant and its signature. An empty inventory is explicit. Help also defines routes, constraints, options, types and effects. |
| 5 · MORE | Remaining concrete alternatives. Include HELP and REFRESH on entry and applicable navigation on each result. Keep real pagination. Group optional copy addresses at the end of MORE (§79). |
| 6 · NONCES | Where §4.1 requires it, three new suggestions distinct from each other and from prebound values on this page. Never reserve a suggestion in storage. |

### 10.2 Metadata fields

```text
PCP: 0.5 | NBL: 0.1
MODULES: core.read core.write nbl.batch std.note std.task std.memory
MODULES: std.board std.ticket core.next
LIMITS: max_url_bytes=2000 max_batch_ops=10 max_text_bytes=1024
LIMITS: confirm_ttl=60
STATE: v5 | UTC: 2026-12-20T12:00:00Z
COVERAGE: COMPLETE | SCOPE: Nordlicht
```

Show PCP, NBL, STATE, UTC and COVERAGE first. Put MODULES and LIMITS after NEXT and before the inventory. The block above groups fields for reference. STATE is the current view. UTC is the original rendering time, retained on an eligible cache hit (§80). Emit OBSERVED_AT separately for materialized data. Preserve the receipt’s original AT and EXECUTED_STATE. A page with an invalid grant, a suppressed preview or an empty HEAD never contains this private document.

## 11. Scoped answers and first-page coverage

The server knows its saved view, visible records and the request target. It usually cannot see the chat prompt. Define useful questions in the workspace configuration. Reuse explicitly published calculations, recently opened items and active work. A project may choose different presets for different authorized views.

### 11.1 Projection rules

1. Identify the view’s purpose and exact field set. Filter records by workspace, grant, deletion state and field visibility before counting, sorting, searching, aggregating or ranking. Keep object references typed.
2. Evaluate only local, pure projections on this snapshot. Use a configured prepared query or dispatch an already validated read plan inside the same read context. No HTTP loopback, ticket issue, claim, external request or receipt write is permitted.
3. Render the answer with source IDs. Show pending decisions, important changes and missing inputs. For currency use exact integer minor units or decimal arithmetic. Round for display only. Do not silently substitute zero for missing evidence.
4. Label the declared view COMPLETE only if all required authorized rows and fields are represented without clipping. Otherwise use PARTIAL and identify missing categories or the next available read. An unknown authorized total stays unknown. Never report counts of hidden records.

### 11.2 Synthetic Nordlicht projection at v5

| Saved question | Projection and verification |
|---|---|
| What changed? | note.1 gives EUR 16, previously EUR 14. note.2 gives 500 copies. Compute EUR 8,000 and EUR 7,000. Display the difference of EUR 1,000. |
| Which note mentions Straße? | Apply the §21 Unicode rules to the saved term STRASSE. note.3 matches. Show the exact spelling as data and name the saved search. |
| What is pending? | task.3 is OPEN, task.1 and task.2 are DONE, dd.1 is OPEN and mem.status describes the outstanding review. Project only fields in scope. |
| What is unavailable? | A partial notes grant may show note.1 alone. Without permission for the quantity, withhold the total and its supporting task or board links. |

A hit displayed inline can answer a user question. Count a search endpoint test only after a separate search request returns its independently verified result. An old cached page may be complete and stale at the same time.

## 12. Registry and action compiler

OpenAPI links illustrate parameter binding from responses. [64] Keep a single operation registry for parsing, validation, help and public menu construction. Intersect it with enabled modules and the current grant. A full Basic entry exposes five pure read operations and ten operations that can change business or control state. Navigation routes do not increase that count.

### 12.1 Internal representation

```text
Candidate = {
  key, caption, context, target_ref?, required_scopes,
  route? | typed_plan?, binding, role, priority, source_slot?
}
binding = READY | NEEDS_INPUT | UNAVAILABLE
role    = READ | PREVIEW | WRITE
```

This record is an internal design contract. It does not extend the Link 0.1 relay schema. Use one of a checked read route or a typed plan for a READY row. Labels consist of an uppercase action key matching `[A-Z][A-Z0-9_]{0,47}`, a short caption and the effect. Each key is unique within one response. It has no authority of its own.

| Source | Values the compiler may use |
|---|---|
| Registry | Static argument kinds, required module, effect, result type, validators and approved preset names. An unknown or disabled operation produces no action. |
| Authorized state | Visible IDs, current object status and revision, reviewed key names and exact read cursors. Keep user-supplied prose outside all control fields. |
| Committed result | Successful typed slots, grant-visible receipt identities and active tickets with an issuing operation. Never use provisional IDs from rolled-back slots. |
| Preset | Fixed text or explicitly declared scalar fields from an approved recipe. Do not turn arbitrary note contents, model outputs or remote markup into a program. |

### 12.2 Terminal decisions

READY means every required component is bound and validated. NEEDS_INPUT keeps the signature in COMMANDS without fabricating a URL. UNAVAILABLE removes the candidate. A catalogue describes permitted operation types even when no current object qualifies. It must not reveal disabled operations, hidden targets or reasons associated with invisible data.

Parse generated plans through the same §20 parser. Any operation outside the allowlist fails the whole candidate. A plan containing a write is WRITE unless the validated opt/dry_run option makes the whole plan a PREVIEW. An effect flag supplied by input text can never authorize a read link.

## 13. Select and bind the next actions

The default is three primary choices. Two and five are experimental settings. Use a deterministic ordering that tests can reproduce from the same authorized state. Different fresh addresses may represent identical navigation decisions.

### 13.1 Candidate pipeline

```text
snapshot = project(grant, current_view, typed_result)
pool = applicable_rules(snapshot) + eligible_presets(snapshot)
pool = filter_scope_state_type_and_expiry(pool)
pool = coalesce_equivalent_intents(pool)
pool = sort_by_priority_then_rule_order_then_stable_key(pool)
rows = bind_validate_measure(pool, configured_base, budget)
NEXT = first_eligible(rows, k=3)
MORE = remaining_rows_and_required_navigation(rows, NEXT)
```

The selection key is semantic. For a route use the relation, typed target and cursor. For a plan use the ordered typed operations, options, argument values and effect. Resolve duplicates before minting randomness. Preserve the chosen program bytes after binding. Do not use this semantic key as the execution digest.

| Priority | Candidate class |
|---|---|
| 0 · Recovery | A current conflict, expiry, live ticket or unresolved outcome selects its specific recovery rule before ordinary navigation. |
| 1 · Result | Direct reads for returned objects, relevant approved read bundles and explicit target-specific previews. |
| 2 · Context | Other valid transitions of the focused object, including separately labeled effects. Prefer local evidence before a change. |
| 3 · Navigation | Collection reads, related objects, help and refresh. Required links are retained even when NEXT is full. |

### 13.2 Reproducible tie breaks

An explicit page rule in §15 fixes the order for its named choices before generic fillers. Within an ordered result keep returned order, then original slot number. For collections use descending numeric IDs. Finish ties by ASCII action key. Do not add a duplicate to reach three. A page may expose fewer choices.

Use one fresh 16-character value per generated batch address and fresh seeds for seeded reads. Generate them server-side from 12 random bytes, with collision checks inside this response. Nonce suggestions are separate. A generated address does not reserve anything. Recheck all mutation preconditions on the real request.

## 14. Precompiled batches and saved reads

Precompile operations that have stable intent and fully known inputs. Use the existing NBL interpreter. An action key names a displayed choice, never a new endpoint, macro language or permission. Keep the approved recipe identifier, ordered steps, input bindings and effect classification in server configuration.

### 14.1 Nordlicht actions

| Key | NBL program after the batch prefix |
|---|---|
| REVIEW | `note/read/1/--/note/read/2/--/task/read/3/--/dd/read/1` |
| QUOTE | `note/read/1/--/note/read/2` |
| SEARCH | `note/search/STRASSE` |
| STATUS | `mem/read/status` |
| PREVIEW_3 | `opt/expect/v5/--/opt/dry_run/--/task/done/3` |
| COMPLETE | `opt/expect/v5/--/task/done/3` |

REVIEW replaces four object requests with one batch evaluated against one read snapshot. The following two lines form its 127-byte address when joined without whitespace. The actual wire body contains a single uninterrupted value.

```text
https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000012/b/
note/read/1/--/note/read/2/--/task/read/3/--/dd/read/1
```

### 14.2 Binding a write preset

For an explicitly configured local workflow, a reviewed template may create a quote note and a linked task. This example assumes that EUR 8,000 is supported by the authorized inputs at v5. It is an optional recipe outside the mandatory seven sample responses. Concatenate the three lines.

```text
opt/expect/v5/--/
note/add/Quote%208000%20EUR/--/
task/add/Check%20quote/prio=high/ref=@1
```

The parser must prove that the first step yields a note. The second refers to that result via a typed slot. No object ID is guessed. A preview uses its own nonce and a distinct program with opt/dry_run. It allocates no IDs. Offer the actual command only when the grant permits both changes. Its URL is displayed as code.

Generate a new candidate if the quoted inputs change. Reject an old plan under the original version guard. Never choose a different target to repair a missing argument. A novel query, title, note or reply still requires supplied input unless an approved preset provides its exact value.

## 15. Transition rules by response type

Use these rules to form the page-specific candidate list. In the fixed fixtures the named order is binding. For another project substitute its approved recipes and actual visible object IDs. A result can have fewer than three eligible choices. Follow a read only when the requested task still needs that information.

| View | Preferred transitions in order | Omit or demote |
|---|---|---|
| Full entry | REVIEW, TASK_3, SEARCH. Include the scoped answer first and all 15 signatures below NEXT. | Other reads, global navigation and secondary presets go in MORE. |
| Partial notes | NOTE_1, NOTES. Show note/read and note/search signatures only. | Do not reveal other collections, prices derived from excluded inputs or write suggestions. |
| Collection | Direct object reads in displayed order. Preserve one complete continuation when more records exist. | Never derive a cursor from the first record. Use the last returned ID exclusively. |
| Search | The exact hit reads, then NOTES and QUOTE where applicable. A zero-hit query offers a relevant list. | Do not invent a search cursor. Keep the more flag. No stored receipt for this read. |
| Review bundle | TASK_3, DD_1, then the optional reviewed FILE_QUOTE preset or a source read. | Hide a preset when any input or permission has disappeared. |
| Open task | QUOTE, PREVIEW_3, COMPLETE. On DONE retain QUOTE and replace both completion choices with TASKS and BOARD. | Suppress ordinary completion on LP-managed work. Require the active lease where applicable. |
| Note, board, memory | Related evidence and parent view first. Bind a deletion stage only to a visible active note. Offer a claim only for an OPEN post. | A deleted reference shows DELETED without text. Arbitrary new memory values and replies remain input-dependent. |
| Help | Main project choices, complete signatures and return navigation. | An example does not become an active command by appearing in help. |

**Reference 0.5.3.** A page boundary does not remove a preset input. Resolve each named dependency in the same scoped snapshot even if a newer record displaced it. The default Nordlicht entry reserves two of its five note rows for the price and quantity when both are available. The list endpoint keeps its original order and cursor. Removal or loss of access still suppresses dependent presets. Respect explicit landing selections.

### 15.1 Navigation invariants

A read refresh has a newly seeded address for that view. A batch refresh uses an entry or a visible receipt read. A seeded route is never an execution route. A next-page link consumes the real cursor. Use rel=next only for actual pagination. NEXT is a section heading for prioritized choices, independent of HTML relation names.

## 16. Receipts, tickets and ambiguous outcomes

**Reference 0.5.3.** A PCP 0.5 batch can contain at most one `note/stage_delete`. Reject the second stage during validation with HTTP 422 `MULTIPLE_STAGES` at that slot, including lenient and dry-run plans. Nothing executes. A stage may accompany other operations. Each confirm or cancel remains the sole operation in a separate batch.

A successful navigation does not imply a stored receipt. The faulty 0.4 search response exposed this distinction by offering a receipt link whose target returned 404. Decide from the persisted result and the current grant. A version delta cannot establish persistence.

```text
show_receipt = stored_row_exists AND same_workspace
               AND same_grant AND receipt_read_visible
show_ticket_actions = correct_issuer AND grant_still_active
                      AND status == STAGED AND now < expires_at
                      AND target_visible AND revision_matches
```

| Condition | Required projection |
|---|---|
| Read or dry run | Show the inline result or plan. No receipt binding, receipt URL, ticket issue, claim or version advance. |
| Successful mutation | Show original slots, executed version and current version. Offer reads of visible affected objects and the stored receipt. A successful UNCHANGED or stage can have a receipt at the same version. |
| Exact replay | Recover immutable slot outcomes before expect. Rebuild actionable choices from current state. Never reissue a consumed or expired ticket. |
| Atomic failure | Return the causal error, slot statuses and no provisional control IDs. No committed receipt. A lenient partial commit preserves actual slot statuses. |
| Active deletion | Present target, preview, deadline and remaining time. Offer inspection, CANCEL and CONFIRM. Bind each terminal action to a different fresh nonce. Never combine either with another operation. |
| Expired or changed target | Hide both terminal choices. Keep the appropriate 410 or 409. Reinspect the target if still visible. The server clock at execution is authoritative. |
| Lost reply | Use the original receipt lookup. If outcome is still uncertain, keep UNKNOWN. Never treat a missing row as proof that a write was rejected. |

### 16.1 Recovery before an error occurs

A reader can discard an entire 409 body. Preserve the original nonce and exact bytes before submitting. A capable client can retain a precomputed lookup address separately from the visible list of existing receipts. Only an advertised Connected deployment has the additional report read in §60. Do not silently convert errors to 200 or issue new effects for a failed retrieval.

## 17. HTML, Markdown and extraction budgets

PCP 0.5 Basic defaults to operator representation C. Its descriptive anchor and adjacent absolute address give a reader two ways to identify one destination. The earlier representation A remains the 0.4 contract. Only authorized READ and side-effect-free PREVIEW choices have anchors. Keep all write commands unlinked.

### 17.1 Exact output shapes

In the illustration, ABS denotes one already resolved URL and LABEL denotes the full trusted caption. Substitute both before rendering. HTML-decode the attribute and sibling text during testing. The resulting addresses must be byte-identical.

```html
<section><h2>NEXT</h2><ul>
<li><a href="ABS">TASK_3 · Read task 3 · READ</a> <span>ABS</span></li>
<li><strong>COMPLETE · Complete task.3 · WRITE</strong> <code>ABS_WRITE</code></li>
</ul></section>
```

Use Markdown headings and one item per choice. For a read, write the caption followed by a space and the complete absolute address in angle brackets. For a mutation, put the entire address in an inline code span without angle brackets. Keep status, effects, IDs and ordering equivalent in both formats. The exact examples in `cases/wire/` use deterministic test identifiers.

### 17.2 Bounded output

| Limit | Rule for PCP 0.5 |
|---|---|
| 2,000 ASCII bytes | Count the configured origin plus raw path, excluding queries (§8). Check both the handover and the target. Enforce field limits separately. |
| 250 characters | Optional short-client rendering ceiling for concrete controls. Count the whole encoded address. A longer supported operation remains in the index. Never truncate a command, substitute aliases on retry or split a transaction implicitly. |
| 1,000 and 1,500 visible characters | Diagnostic prefix lengths for comparing priority and catalogue order. Measure the actual entry. These are engineering probes and carry no provider guarantee. |
| 15,000 UTF-8 bytes | Initial response size target. Reduce optional excerpts and low-priority alternatives first. Preserve the outcome, scoped evidence, required navigation and permitted signatures. Record a budget miss if the minimum is larger. |

Mark an unsupported short profile explicitly. Avoid hidden menus, script dependencies, speculative fetches and a second fetch for essential controls. Third-party tools may impose lower limits (§87). A handover can lengthen the URL. Keep programs short where practical.

### 17.3 Reader representation R

When selected, R renders READ, PREVIEW and WRITE as a trusted label with effect and an inert `op=` token (§78). Omit absolute addresses from generated controls and route examples. Preserve the full authorized user data, including URLs. Operator copy addresses follow §79.

## 18. Request lifecycle and example trace

Keep the existing route parser and transaction engine. Insert a projection layer between the typed result and the HTML or Markdown serializers. Validate a generated plan through the same parser as a received one. Generating the menu must never dispatch the operations it describes.

### 18.1 Storage boundary

1. Separate the query from the raw path (§8). Check origin, method, framing and length. Apply HEAD and preview handling before any lookup, redirect or cache access. Route an optional handover through §79. For a capability request negotiate format and view, resolve the grant and validate the route or typed plan.
2. Apply §6.2. Only eligible reads and dry runs may reuse a response under §80. On a committed write record its immutable receipt before returning success. A lost response after commit does not undo that result.
3. For a read, use the same consistent view for rows, version and action prerequisites. For a mutation, capture the committed projection under the lock or open one fresh authorized read snapshot after commit. In the latter case CURRENT_STATE may exceed EXECUTED_STATE.
4. Bind and encode the approved controls. Validate the final serialized bytes and current grant before serving private fields. On rendering failure preserve any committed receipt. Emit a generic failure and let the caller reconcile. Never rerun the batch to regenerate the page.

### 18.2 Verified expectations for the sample sequence

| Request chosen from the prior view | Expected server observation |
|---|---|
| Entry at v5 | All 15 signatures, 16 read controls (anchors in C) and three suggestions. The approved quote and saved search are already visible. |
| REVIEW, then TASK_3 | Four read slots in one snapshot. No receipt. The task is still OPEN and the three task-specific options are present. |
| PREVIEW_3 | A validated plan against v5. The task stays OPEN. No new receipt or object. |
| COMPLETE under an authorized intent | One committed state transition to v6. The stored receipt identifies task.3. Replaying the same bytes does not create another change. |
| Read task.3 again | DONE and no completion controls. A different new program that still requires v5 fails with VERSION_CONFLICT. |

Run the deletion example separately on the initial v5 fixture. Do not mix it with the v6 task sequence or the separate v42 P01 and LP examples. Matching sample pages verifies representation only. The actual transaction and HTTP round trips remain live acceptance tests.

# Part II · PCP Batch Language 0.1 · §§19–24

## 19. The abstract execution plan

NBL takes a program and a registry. A compiler returns an ordered, typed plan or a static diagnostic. The runtime supplies storage, transaction control, a clock and any deployment-specific limits. No part of the abstract plan requires an HTTP request, host name or capability.

### 19.1 Interfaces

```text
compile(program_bytes, registry, limits) -> Plan | Diagnostic
Plan        = { opts, ops[] }
Operation   = { slot, op, args[], kwargs, returns }
Diagnostic  = { code, slot? }
execute(plan, transaction, clock) -> outcome, slots[], changed
```

A registry declares each operation’s positional types, named parameters, result type, owning module, local effect and access mode. Bind these declarations for the entire execution. Read operations cannot write. Unknown operations or unsupported external effects fail before the first operation runs.

### 19.2 Values and dependencies

The program below uses the NBL text format. Its second slot accepts an ID of type task. It refers to the first result and retains its own stable slot number. The same bytes have the same parse when supplied in a file, an application or the PCP binding.

```text
task/add/Call%2014:00/--/task/done/@1
 
1  task/add   args=["Call 14:00"]   returns=task
2  task/done  args=[{slot: 1}]      returns=task
```

There are no loops, branches or nested expressions. A static pass can validate the dependency graph. Whether a named target still exists and which worker owns a claim are runtime questions.

### 19.3 Directives

| Directive | Meaning |
|---|---|
| `opt/expect/v42` | Require v42 for a new execution. The host resolves an exact replay first. |
| `opt/dry_run` | Return the typed plan after checking the version. Allocate no object IDs or tickets. Do not reserve a nonce or promise success at runtime. |
| `opt/lenient` | Isolate domain errors per operation. Static errors, version conflicts and infrastructure failures still stop the entire batch. |
| `opt/view/receipt` | Omit the extra workspace snapshot. Keep slot results and explicitly requested first-run read data. |

The host owns serialization, retry identity and response delivery. The language owns static diagnostics, slot order, dependency resolution and execution outcomes. The PCP binding maps those outcomes to HTTP as described in §8.

## 20. NBL grammar and byte handling

The canonical text form uses EBNF for structure and regular expressions for terminal tokens. Match each complete token. Quotes delimit literals. Both hex cases are accepted. This grammar applies independently of the transport.

```text
program    = { option, sep }, operation, { sep, operation } ;
sep        = "/--/" ;
option     = "opt/", ( "expect/v", version | "dry_run"
                       | "lenient" | "view/receipt" ) ;
operation  = name, "/", name, { "/", segment } ;
name       = [a-z][a-z0-9_]{0,31}
segment    = ( [A-Za-z0-9._~@=:-] | "%" HEX HEX )+
HEX        = [0-9A-Fa-f]
version    = "0" | positive ;
positive   = [1-9][0-9]{0,18}
```

### 20.1 Parsing order

1. Read the original ASCII bytes. The PCP binding passes only the part after the batch prefix. Do not use the already decoded path or apply a form decoder. Structural boundaries must be identified before decoding. [7–9]
2. Split on raw slashes. The segment `"--"` (two hyphens) separates groups. Empty segments, a separator at either end and groups with fewer than two names are `BAD_GRAMMAR`. Names, option syntax and parameter keys remain raw ASCII.
3. Consume the required positional values in registry order. Only subsequent segments are named parameters. Split those at the first literal equals sign. Missing positionals yield `MISSING_ARG`. Empty values, unknown keys and duplicate keys yield `INVALID_PARAM`.
4. Decode each value once using strict percent decoding and UTF-8. Reject `"."` (one dot), `".."` (two dots) and `"--"` as whole values with `RESERVED_VALUE`. Never trim, decode twice or convert plus signs to spaces.
5. Check every slot, backward reference and batch constraint before execution. The first operation is slot 1. Directives precede all operations and occur at most once each. Require 1–10 operations. IDs start at 1. Versions start at 0. Both stop at 9,223,372,036,854,775,807.

**Reference 0.5.3.** Use `BAD_GRAMMAR` for malformed group or segment structure. An otherwise valid value containing an illegal raw byte, including `+`, `,` or `!`, gives HTTP 400 `INVALID_ENCODING` at the operation slot. The corresponding encoded values are `%2B`, `%2C` and `%21`. Do not translate a plus to a space.

### 20.2 Text and control characters

A literal colon is legal in values, as in `task/add/Call%2014:00`. Raw whitespace is invalid. Only TEXT permits encoded line feed `%0A` and tab `%09`. Reject all other C0 controls, carriage return and DEL, including `%0D%0A`. Every other type rejects all C0 controls. Malformed bytes and forbidden controls produce `INVALID_ENCODING`. [8]

```text
note/add/A%2F--%2FB       one TEXT value containing A/--/B
note/add/%252F            a literal %2F after exactly one decode
note/add/--               BAD_GRAMMAR     (trailing separator)
note/add/%2D%2D           RESERVED_VALUE  (when received as encoded)
```

## 21. Standard Library and type rules

The optional Standard Library defines 15 signatures. Groups are std.note, std.task, std.memory (mem), std.board (dd) and std.ticket. The Basic test grant covers all five. Custom registries may define other operations without changing the grammar.

| Operation | Required values | Optional keys | Result and action |
|---|---|---|---|
| `note/add` | TEXT | — | note · create |
| `note/read` | ID.note | — | note · retrieve |
| `note/search` | TEXT | — | list · find visible notes |
| `note/stage_delete` | ID.note | — | ticket · prepare deletion |
| `task/add` | TEXT | prio, due, ref | task · create as OPEN |
| `task/read` | ID.task | — | task · retrieve |
| `task/done` | ID.task | — | task · mark as DONE |
| `mem/set` | KEY, TEXT | — | memory · append revision |
| `mem/read` | KEY | — | memory · latest revision |
| `dd/post` | TEXT | ref | dd · create board post |
| `dd/read` | ID.dd | — | dd · retrieve |
| `dd/claim` | ID.dd | — | dd · claim once |
| `dd/reply` | ID.dd, TEXT | ref | dd · create child post |
| `ticket/confirm` | TICKET | — | void · complete deletion |
| `ticket/cancel` | TICKET | — | void · cancel deletion |

### 21.1 Values and references

TEXT contains 1–1,024 UTF-8 bytes after decoding. KEY matches `name`. Priorities are low, normal and high, with normal as the default. A due date is a valid Gregorian date in YYYY-MM-DD form, years 0001–9999. Missing due dates and references are null. TICKET is a literal `t_` followed by 22 Base64url characters. [10]

ID.x accepts a positive decimal ID or a complete `@n` pointing to a prior slot returning x. A ref accepts `note.12`, `task.7`, `dd.19` or a prior result of one of those types. Results of type list, memory, ticket and void cannot serve as references. Reject invalid or forward slots as `BAD_REF` and incompatible types as `REF_TYPE`.

The title in `task/add/prio=high` is the literal text `prio=high`. Likewise, `note/add/@1` stores `@1`. An operation can refer to an earlier ID only where the registry declares an ID or REF slot.

### 21.2 Search equivalence

Apply Unicode 15.0.0 default full case folding to both strings, using mappings C and F. Compare literal substrings without normalization or locale tailoring. Thus `kaffee` matches `Kaffeebohnen` and `STRASSE` matches `Straße`. Percent and underscore are ordinary data. Preserve original text. SQLite’s default LIKE behavior is insufficient. [31–33]

## 22. Execution and partial results

A well-typed plan can encounter a missing object, an expired ticket or a concurrent claim. The transaction decides those outcomes. Static errors stop the complete plan even in lenient mode.

### 22.1 Slot outcomes

| Slot status | Meaning |
|---|---|
| `OK` | The operation completed, including a successful read or an unchanged task. |
| `ERROR` | The operation encountered the reported domain error. |
| `ROLLED_BACK` | An earlier operation succeeded provisionally. The atomic transaction was then rolled back. Suppress provisional IDs. |
| `NOT_RUN` | A prior error stopped execution in atomic mode. |
| `SKIPPED_DEPENDENCY` | In lenient mode, at least one referenced slot failed or was skipped. Propagate this condition through dependent slots. |

Atomic mode is the default. On the first domain error, roll back the transaction. In lenient mode, create a savepoint per slot. On a domain error, roll back to that savepoint, release it and continue independent work. Release successful savepoints as well. A database failure aborts the batch. [13]

A lenient execution with successes and errors returns PARTIAL. A completed write plan stores the partial receipt. If no slot succeeds, return ERROR without a receipt. An identical retry of a committed request changes the outer code to `ALREADY_APPLIED`. Preserve the original slot statuses and numbering.

A failed atomic run leaves no receipt. Resubmission can succeed later if conditions change. A client with an unknown outcome should first query the receipt for the original nonce.

### 22.2 A failed dependency

The following separate example starts with an already claimed board item 19 and open task 3. Only operation 3 can succeed.

```text
opt/lenient/--/dd/claim/19/--/task/add/Review/ref=@1/--/task/done/3/--/dd/reply/@1/OK
```

Replaying this request after the workspace reaches v47 produces the following receipt.

```text
RESULT: PARTIAL | CODE: ALREADY_APPLIED | ORIGINAL_CODE: BATCH_PARTIAL
EXECUTED_STATE: v43 | CURRENT_STATE: v47 | AT: 2026-12-20T09:20:00Z
MODE: lenient | OPS: 1/4
@1 ERROR              | dd/claim  | dd.19  | CLAIM_CONFLICT
@2 SKIPPED_DEPENDENCY | task/add  | source=@1
@3 OK                 | task/done | task.3 | TASK_COMPLETED
@4 SKIPPED_DEPENDENCY | dd/reply  | source=@1
```

A replay reports the committed partial result. Re-executing the failed subgraph is a separate intent and requires a new plan. The status of slot 3 remains independent of the claim error.

## 23. Reference case P01

The starting workspace is v42. Task 3 is open. The next free IDs are 12 for notes, 7 for tasks and 19 for board posts. The German test strings are retained byte for byte from Draft 1 so the fixture and the length calculation remain reproducible.

### 23.1 Program

Concatenate these five lines without line breaks. The batch creates a note about a completed A/B test, adds a high-priority follow-up, closes the existing task and posts a message. The new task and the message both refer to the new note.

```text
opt/expect/v42/--/
note/add/A%2FB%20Test%20fertig/--/
task/add/Ergebnis%20auswerten/prio=high/ref=@1/--/
task/done/3/--/
dd/post/Batch%20durch/ref=@1
```

| Part of the address | ASCII bytes |
|---|---|
| `https://node.example/0.4/` plus a 22-character capability | 47 |
| `/n/` plus a 16-character nonce and `/b/` | 22 |
| Program without line breaks | 145 |
| Original 0.4 address | 214 |
| `https://node.example/pcp/0.5/` plus cap, prefix and unchanged program | 218 |

### 23.2 First receipt

```text
RESULT: OK | CODE: BATCH_EXECUTED | MODE: atomic | OPS: 4/4
EXECUTED_STATE: v43 | CURRENT_STATE: v43 | AT: 2026-12-20T09:20:00Z
@1 OK | note/add  | note.12 | NOTE_CREATED
@2 OK | task/add  | task.7  | TASK_CREATED   | ref=note.12
@3 OK | task/done | task.3  | TASK_COMPLETED
@4 OK | dd/post   | dd.19   | DD_POSTED      | ref=note.12
```

OPS counts OK slots over all executable slots. Options take no slots. Keep user text outside these lines. A snapshot following the receipt belongs to CURRENT_STATE. Read that field and the snapshot from the same consistent view.

**Reference 0.5.3.** The compact slot form above is the default. Two successful operations have labeled fields as shown in the §74 stage and search fixtures.

```text
@1 OK | note/stage_delete | OBJECT: note.3 | CODE: DELETE_STAGED
@1 OK | note/search | CODE: SEARCH_RESULT | IDS: note.3 | MORE: false
```

**Successful dry runs.** Return HTTP 200 after validation and the applicable version check. Use the actual mode, executable operation count N and observed version. OPS is 0/N. Render plan rows in slot order. No receipt, ticket or ID is allocated. The workspace version and nonce binding remain unchanged. For example, given `opt/dry_run/--/note/add/Hello` at v5 the native Workspace emits

```text
RESULT: OK | CODE: DRY_RUN | MODE: atomic | OPS: 0/1 | CURRENT_STATE: v5
PLAN @1 | note/add(Hello) -> note | EFFECT: WRITE
```

Each Workspace row has the operation name, decoded positional arguments followed by named arguments in parentheses, the declared result type and READ or WRITE effect. Treat argument text as data. Attribution and any EXPECT_POLICY or EXPECT_REQUIRED_BY diagnostic may precede the plan. Installed applications may use the compact form `@1 PLAN | weather/current | EFFECT: READ` without argument values.

### 23.3 Replay after other work has advanced the workspace

```text
RESULT: OK | CODE: ALREADY_APPLIED | ORIGINAL_CODE: BATCH_EXECUTED
EXECUTED_STATE: v43 | CURRENT_STATE: v47 | AT: 2026-12-20T09:20:00Z
```

The excerpt omits the unchanged mode, count and four slot lines. The node returns the original IDs and time. A new nonce with the same v42 expectation at v47 instead produces VERSION_CONFLICT. In an atomic run that fails at slot 3, the statuses are ROLLED_BACK, ROLLED_BACK, ERROR and NOT_RUN. The version remains v42.

## 24. Operation contracts and persistence

The following table supplies the result codes for the Standard Library. Every operation runs inside the local transaction. In the 15-operation registry, read and search are pure. All other operations declare write access, including those that can return UNCHANGED.

| Operations | Slot codes and returned data |
|---|---|
| `note/add`, `note/read`, `note/search` | `NOTE_CREATED`, `NOTE_READ`, `SEARCH_RESULT`. Search returns at most five visible IDs in descending order and a flag `more=true` or `more=false`. An empty result succeeds. |
| `note/stage_delete` | `DELETE_STAGED`, ticket ID, target and expiry. The preview identifies the text and target revision. Replay retains the original deadline. |
| `task/add`, `task/read`, `task/done` | `TASK_CREATED`, `TASK_READ`, `TASK_COMPLETED` or `UNCHANGED`. A task ID returned with `UNCHANGED` remains a valid reference. |
| `mem/set`, `mem/read` | `MEMORY_APPENDED`, `MEMORY_READ`. Revision numbering starts at 1 per key. A new request with identical text and a new nonce appends another revision. |
| `dd/post`, `dd/read`, `dd/claim`, `dd/reply` | `DD_POSTED`, `DD_READ`, `DD_CLAIMED`, `DD_REPLIED`. A post or reply starts OPEN. A reply returns its own new ID. A claim changes only the target's status. |
| `ticket/confirm`, `ticket/cancel` | `NOTE_DELETED`, `TICKET_CANCELLED`. The slot may identify the affected note as information. Its return type is void. |

### 24.1 Record identity and pagination

Each workspace owns its records and monotonically increasing version. Different grants can address the same workspace. Revoking a grant ends access through that grant, including access to its receipts. The workspace version and the object revision serve different purposes.

List routes return at most five visible records in descending ID order. If more exist, offer a target ending in `/before/{id}` using the last returned ID. Show its full URL in C or its operation token in R. The next page selects strictly smaller IDs. Search returns at most five matches in the same order and a boolean more flag.

A new reference requires an existing visible target in the same workspace. Existing references to a subsequently deleted note retain type and ID and display `DELETED` without its content. A new read returns `NOT_FOUND`. The protocol defines a logical deletion. Physical removal from backups and replicas is a separate storage decision.

### 24.2 Implementation notes

Each memory key starts at revision 1. Set appends even if the new value equals the previous value. A task completed twice returns UNCHANGED on the second distinct request. Its ID remains usable. A board reply retains a parent ID and returns its own new ID. Only a conditional transition from OPEN to CLAIMED can acquire a post.

Use the type and effect rules in §§12 and 21. The sample store in §74 includes local identities, logical deletion, board entries, grant isolation, memory revisions and typed references. The earlier baseline schema is a limited test fixture.

For the PCP profile, `mcp/*` and `exit/*` remain reserved and fail with EXTERNAL_UNSUPPORTED. Section 29 defines a separate, optional job model that records local acceptance and external completion independently.

# Part III · Liberation Protocol 0.1 · §§25–33

## 25. Liberation Protocol module map

LP 0.1 is a proposed extension for independently operated workspaces. Its unit of interoperability is a named module. A directory can be useful on day one. A task service, a replica and a migration tool can be added independently. The following contracts have not been tested against live nodes.

### 25.1 Dependencies

| Module | Advertised name | Minimum dependency and purpose |
|---|---|---|
| LP-01 | `lp.discovery` | core.read. Describe a node and its declared services. |
| LP-02 | `lp.federation` | LP-01. Resolve workspace-qualified references. |
| LP-03 | `lp.dead_drop` | LP-02 and std.board. Exchange durable messages. |
| LP-04 | `lp.tasks` | LP-02, std.task and std.note. Coordinate time-limited ownership of work. |
| LP-05 | `lp.services` | LP-01 and std.note. Record local job acceptance and subsequent outcomes. |
| LP-06 | `lp.bridges` | LP-05. Expose a declared mapping to an external tool interface. |
| LP-07 | `lp.replication` | LP-02. Publish consistent, read-only snapshots. |
| LP-08 | `lp.portability` | LP-02. Transfer a workspace and preserve stable references. |
| LP-09 | `lp.availability` | LP-07. Report replica state and support controlled recovery. |

### 25.2 Common rules

Every LP implementation exposes PCP reads. The writable operations in §§27–29 require core.write, nbl.batch and the listed application modules at the receiving authority. Each module advertises which operations this grant can use. Readers need only the published views. Operators choose the deployment order subject to the dependencies above.

A workspace has one writable authority at a time. It assigns local object IDs, checks its own grant and commits its own version. No NBL slot, transaction, ticket or receipt spans authorities. A client carrying work to another node needs that node’s own capability. Never append a source capability to a remote destination. Bind core.next only within the selected authority.

A record received from another node is data. Reading a post, opening a directory or restoring a replica must never execute commands contained in a record. LP specifies portability and coordination. It makes no claim of anonymous routing, uninterrupted operation or universal client access.

## 26. LP-01 and LP-02. Discovery and federation

LP separates the location of a node from the identity of the workspace it serves. This allows a project citation to survive a move. A reader still needs current access to the destination.

### 26.1 Directory records

An LP-01 node advertises `B/lp/node`. LP-02 adds `B/lp/directory`. Each endpoint is a read view under the current grant and accepts the seeded form in §4. A directory entry contains the following fields. A deployment may use a single entry for a standalone node.

```text
DIRECTORY: https://directory.example/identity/studio
WORKSPACE: nordlicht-7a    NODE: studio-a    EPOCH: 3
ROLE: primary             STATE: v42       PCP: 0.5    LP: 0.1
MODULES: lp.discovery lp.federation lp.dead_drop lp.tasks
SEEN_AT: 2026-12-20T09:00:00Z
ENTRY: https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA
```

The fragment shows LP modules only. WORKSPACE and NODE match `[a-z][a-z0-9_-]{0,62}` and are unique within the directory. WORKSPACE is stable across a move. NODE identifies a deployment. EPOCH is a positive generation number advanced on authority transfer. STATE is the last observed workspace version. SEEN_AT describes that observation.

A directory MAY omit ENTRY for a restricted destination. Publishing a capability in a directory shares it with every reader of that directory. List it only where this is intended. A directory entry describes a destination. Authorization is checked again by the destination.

DIRECTORY is a stable public identifier chosen by the directory operator. It carries no grant and requires no network lookup. Nodes in a federation agree on this identifier before exchanging records.

### 26.2 Reference resolution

Within one directory, a qualified reference has the form `workspace:type.id`. For example, `nordlicht-7a:note.17` and `review-4c:note.17` denote distinct notes. Store the directory identity alongside the reference when moving it across directory boundaries. Bare `note.17` always means the local workspace. The NBL REF type stays local.

Resolve the workspace, select its current primary and verify that the entry view confirms the workspace and epoch. If the destination is missing, return UNRESOLVED. Conflicting primaries produce AUTHORITY_CONFLICT. A client never selects a writer by fastest response. Inspect a directory record only when needed. Do not follow cycles recursively.

### 26.3 Record revisions

LP views of individual notes, tasks and posts include TYPE, ID and REVISION. Revisions start at 1 per record. Increment once per committed operation that changes that record. A read, an unchanged result or a rollback leaves the revision intact. A multi-operation commit can change several revisions while advancing STATE just once.

## 27. LP-03. Shared boards and message delivery

A shared board supports two cases. Several agents with access to one workspace can directly share a post. If two workspaces need separate copies, an authorized participant delivers a message to the destination. Each copy belongs to its own workspace.

### 27.1 One workspace

Use `dd/post` to create a durable message. The receiver reads the board, claims an OPEN item and replies using its ID. A reply is a new post with a parent ID. The original claim persists. There is no implicit timeout, task completion or execution of the text. A consumer that needs renewable ownership uses LP-04.

### 27.2 Delivery between workspaces

The receiving node may advertise `drop/deliver`. This extension accepts a directory-qualified dd reference, a positive source revision and TEXT. It creates a local dd record with immutable origin metadata. This is a local write returning type dd. The sender selects the text to disclose. The destination does not fetch or execute the source.

```text
drop/deliver/nordlicht-7a:dd.19/1/Check%20the%20quote
RESULT: OK | CODE: BATCH_EXECUTED | EXECUTED_STATE: v9
@1 OK | drop/deliver | dd.5 | DELIVERED
```

| Destination observation | Required local behavior |
|---|---|
| New source record and revision | Store the copy, source reference, source revision and decoded text together. |
| Same delivery under a new nonce, same text | Return the existing local dd ID with UNCHANGED. No new post or version increase. |
| Same delivery key, different text | Return DELIVERY_CONFLICT. Leave the existing post unchanged. |
| Response lost | Reconcile the original destination receipt. An identical retry is safe under the binding. |

The delivery key is the destination workspace plus the source directory identity, workspace, type, ID and revision. Accept only source workspaces in the receiver’s configured directory. The sender supplies the origin reference. An authorized recipient can verify it separately.

The sender’s original post stays unchanged. A destination receipt proves local storage only. A second explicit message carries a reply back if needed. No worker starts merely because a post exists.

## 28. LP-04. Distributed task ownership

A shared task must have one authority. Other nodes may cite it. An agent takes a time-limited lease at the authority, reads the source material and submits an outcome there. A generation counter prevents a late result from overwriting a newer assignment.

### 28.1 Registry extension

| Operation | Typed inputs | Effect at the authority |
|---|---|---|
| `work/claim` | ID.task | Acquire an open or expired task. Increment generation and return an expiry. |
| `work/renew` | ID.task, generation | Extend the current unexpired lease. Preserve the generation. |
| `work/finish` | ID.task, generation, ID.note | Record a visible local result, close the task and return the task ID. |
| `work/release` | ID.task, generation | End the active assignment. Keep the generation counter. |

All four operations return task and declare local write access. Generation is a positive decimal integer with the ID range in §20. Return it as metadata. It is not a slot reference. Each acquisition requires a subsequent request to use its issued generation.

### 28.2 State transitions

Help declares whether new tasks are managed. Store this flag at creation. Managed tasks start at generation zero without a lease. Read the authority’s clock after taking the writer lock. The node advertises lease_seconds in help. The example uses 120 seconds. Assign expiry as now plus the duration.

```text
09:00:00  worker A claims task.42    generation 7   expires 09:02:00
09:02:00  worker B claims task.42    generation 8   expires 09:04:00
09:02:05  worker A submits result    STALE_LEASE    no change
09:02:20  worker B submits result    DONE           result note.18
```

A lease is current while now is strictly earlier than expiry. Expiration alone causes no write. Reject a claim against an active lease or completed task with CLAIM_CONFLICT. Reject renew, release or finish with a stale generation, wrong grant or expired lease using STALE_LEASE. Bind the lease to its issuing grant. Distinct agents sharing one grant are indistinguishable.

A managed task rejects ordinary `task/done` with LEASE_REQUIRED. A successful finish records the result and releases the lease in one transaction. Other tasks keep their Standard Library semantics.

Menus for managed work suppress ordinary task/done. Only the current owner can receive a bound finish candidate with the validated generation and a visible result.

## 29. LP-05 and LP-06. Services and bridges

A node can describe a named service whose work continues outside the transaction. The local receipt records a durable request. A subsequent observation records the external result. An external system has its own failure modes and may be unable to undo an action.

### 29.1 Service records

The read view `B/lp/services` lists service names, accepted input types, output schemas and service versions. A permitted `job/submit` takes a service KEY and a local ID.note. Resolve the visible note and capture its revision with the service version. Return type job. The only effect inside the batch is inserting the local job record.

```text
job/submit/quote_check/18
@1 OK | job/submit | job.7 | ACCEPTED
 
GET B/lp/job/7
JOB: job.7 | SERVICE: quote_check | STATUS: SUCCEEDED
INPUT: note.18 | REVISION: 1 | OUTPUT: note.19
```

| Status | Meaning |
|---|---|
| ACCEPTED | The job exists locally. No external outcome has been observed. |
| RUNNING | The authorized worker has started the job. |
| SUCCEEDED or FAILED | A final outcome is known and recorded with its observation time. |
| UNKNOWN | The worker cannot establish the outcome. Reconcile this job ID before considering any new action. |

Commit the job and local receipt before a worker can observe the work. A rollback leaves no job. Duplicate submissions using the same nonce return the original job. If a response is lost after external execution, avoid automatic redispatch until the destination can confirm the outcome. No exactly-once external delivery guarantee is implied.

### 29.2 Optional tool mappings

An LP-06 adapter publishes a fixed service mapping and input schema version. Only explicitly configured services are eligible. Unknown services and unsupported argument shapes fail planning. A job never accepts a caller-selected network destination, shell command or executable supplied as record text.

An adapter may use MCP tool discovery and input schemas, or associate A2A tasks and artifacts with local jobs. Those transports keep their native methods. The PCP-facing boundary still uses GET. Do not advertise a bridge until its mapping and error behavior have been tested. [14, 15]

## 30. LP-07. Read-only replication

A replica can answer a read while the primary is busy or unavailable. It may lag. To make that lag visible, a replica identifies its source, epoch and applied version on every view. It never accepts a write, issues a ticket or offers write nonces.

### 30.1 Snapshot contract

LP-07 begins with complete snapshots. A snapshot represents one committed workspace version under one authority epoch. The producer uses a consistent read transaction. The consumer stages the image separately and exposes it only after validation.

```text
WORKSPACE: nordlicht-7a | SOURCE: studio-a | EPOCH: 3
VERSION: v46 | CAPTURED_AT: 2026-12-20T09:12:00Z
SCHEMA: pcp-workspace-1 | KIND: full
COUNTS: note=14 task=8 dd=6 memory=3 tombstone=1
```

| Section | Required content |
|---|---|
| Manifest | Workspace, source, epoch, version, capture time, schema and counts for every included collection. |
| Records | Stable typed IDs, revisions, original text, task status, board parent IDs, references and memory history. |
| Deleted objects | Type, ID and terminal revision only. A tombstone preserves references without restoring content. |
| Extensions | Declared module versions and data required to render the selected view. Abort on an unsupported required extension. |

### 30.2 Applying a snapshot

Check the configured source, identity, epoch, schema, per-type counts, unique IDs and reference integrity. A missing parent, count mismatch or duplicate ID rejects the entire candidate. Keep the previous image visible. Reapplying the same image is a no-op. A different image claiming the same identity, epoch and version is a conflict.

Within one epoch, a replica must not replace a newer image with an older one. An epoch change requires an explicit authority update. The receiver installs a validated image atomically and reports its own observation time. Never present an older image as the current primary state.

Access grants, tickets, write credentials and replayable requests are excluded from replica data. The replica issues its own read links. A copied job is an observation only. Automatic execution from copied data is prohibited.

A replica excludes all writable actions, tickets and mutation suggestions. Its visible coverage is local to the stated epoch and revision.

## 31. LP-08 and LP-09. Moving a workspace

Portability means a project retains its IDs, references, revisions and work history after an operator change. Availability means a reader can identify an eligible alternate view. The ability to read a replica does not grant the right to promote it.

### 31.1 Planned transfer

LP-08 uses the full image format in §30, including extension data required for continued operation. It may read an operator-provided export without running a replica. The transfer process below is an administrative procedure. No new public write endpoint is implied.

1. Quiesce writes at the source. Stop workers, reconcile pending jobs, expire or release active leases and invalidate outstanding tickets. Preserve the highest generation issued per task.
2. Capture the final committed version and next unused IDs per type. Export records, tombstones, revision history and unresolved job evidence. Keep historical receipts as an offline audit record at the source.
3. Import into an inactive destination. Check counts, references, ID sequences, schema compatibility and final state. A second import of the identical image creates no duplicates.
4. Retire the old writer before activating the new one. Advance the authority epoch, retain the workspace ID and version, issue fresh grants and update the directory. Verify reads and one new write.

If verification fails before activation, keep the target inactive. Once the new authority has committed changes, a rollback requires a new controlled transfer. Never resume both writers. Old links, leases, tickets and nonces confer no authority on the destination. Reconcile old uncertain requests before issuing new intent.

### 31.2 Read continuity

| Condition | Reader or operator decision |
|---|---|
| Primary available | Use the primary for current state and every write. |
| Primary unavailable, replica meets the minimum known version and epoch | Show the replica role, version and capture time. Serve only reads. |
| Replica behind or authority disputed | Surface STALE_REPLICA or AUTHORITY_CONFLICT. No automatic write failover. |
| Failure during transfer | Keep the target inactive until the old writer is known to be fenced off. |

LP-09 makes no quorum or automatic promotion claim. Directory records can go stale. When the single-writer condition cannot be established, retain read-only service and report the last confirmed state.

## 32. Worked example across two nodes

This design example continues Nordlicht from §5. It is independent of the P01 fixture. The studio owns workspace nordlicht-7a at v42, epoch 3. The reviewer owns review-4c at v8. The studio adds LP-04 to §3.2. Both nodes support LP-03. Task 42 is managed and unleased. Board post 19 asks for a price check.

### 32.1 One assignment, two version histories

| Step | Studio | Review | Observable result |
|---|---|---|---|
| 1. Read the brief | v42 | v8 | A chat reads 500 copies at EUR 16. The amount is EUR 8,000. No state changes. |
| 2. Acquire work | v43 | v8 | A local agent claims task 42. The authority issues generation 1 with a 120-second deadline. |
| 3. Prepare the quote | v44 | v8 | A note and a reply commit together. The new note is 18 and the reply is 20. Both records belong to the studio. |
| 4. Request review | v44 | v9 | An authorized delivery copies post 20 into the review board as post 5. |
| 5. Review and return | v45 | v10 | The reviewer adds reply 6 at v10. A separate delivery copies that reply to the studio as post 21 at v45. |
| 6. Complete work | v46 | v10 | The original worker finishes the task within the lease, citing note 18. The studio can now capture a v46 image. |

### 32.2 Two studio requests

```text
opt/expect/v43/--/note/add/Quote%20EUR%208000/--/dd/reply/19/Review/ref=@1
 
opt/expect/v45/--/work/finish/42/1/18
```

The first line is step 3. The second is step 6 with a new nonce. The intervening review changes the studio version. Referring to note 18 across batches requires its concrete ID. A slot such as @1 is scoped to the batch that created it.

### 32.3 What a new chat can verify

A new reader can retrieve the final quote, the completed task and the returned review from the studio. If the second delivery failed, the reviewer could already be at v10 while the studio was still at v44. Only the destination receipt establishes delivery. No global version exists.

After an LP-08 move, the citation `nordlicht-7a:note.18` still identifies the quote. The directory now resolves it to the new primary at epoch 4. The destination issues its own entry link.

## 33. LP acceptance criteria

Run each case against two isolated nodes with separate grants and a synthetic directory. These tests are proposed. Publish results only for the modules and operations the implementation advertises. The earlier offline suite covers none of these distributed outcomes.

| ID | Setup and action | Required observation |
|---|---|---|
| F01 | Publish a read-only LP-01 directory with no NBL runtime. | Inspect the node and open an allowed view. No nonce or write operation is offered. |
| F02 | Give two workspaces in one directory different notes with ID 17. | Each qualified reference resolves to its owner. A bare ID never resolves remotely. |
| F03 | Present two primaries for one workspace at the same epoch. | Report AUTHORITY_CONFLICT. Never send a write to either candidate. |
| F04 | Deliver the same source revision twice with different nonces. | One destination record and one version advance. The second response reports the original ID. |
| F05 | Deliver conflicting text under that delivery key. | DELIVERY_CONFLICT. Original text and revision remain intact. |
| F06 | Two workers claim the same available task concurrently. | One live lease. The other receives CLAIM_CONFLICT. |
| F07 | Give B a new lease exactly at A’s deadline. Then submit A’s late finish. | Generation advances. A gets STALE_LEASE. B can finish once. |
| F08 | Abort a batch after recording a job and before commit. | No visible job, receipt or dispatch. |
| F09 | Lose the external response after the service accepts the job. | Preserve the job ID and report UNKNOWN until reconciliation. No blind second dispatch. |
| F10 | Stage an image with a missing parent or incorrect count. | Reject the image. Keep the prior complete snapshot visible. |
| F11 | Import an identical final image twice and switch authority. | Stable IDs, one primary, no duplicates. Old grants and tickets do not authorize the target. |
| F12 | Make the primary unavailable while the replica trails a known commit. | Report STALE_REPLICA. Do not silently promote the replica or offer writes. |

### 33.1 Minimal acceptance record

Record module and version, fixture ID, data versions before and after, authority epoch, observable status, object counts and manual interventions. Distinguish an unavailable prerequisite from a failed assertion. Keep all capability values and private text out of the report.

# Part IV · PCP Link 0.1 · §§34–61

## 34. PCP Link 0.1 and its compatibility boundary

Link 0.1 is an independent implementation track. Its Direct and relay examples keep the 0.4 HTTP binding. Quick shares one approved capture. The closed relay schema cannot carry arbitrary NEXT programs. Do not mount that schema on the new Basic listener. To run the proposed Quick fixture, approve one read and select Share.

```sh
pcp-link share -- ./demo-mcp --fixture nordlicht
```

### 34.1 Build map

| Sections | What to implement |
|---|---|
| 35–36 | Select the operator and scope. Quick holds a temporary grant in memory. Connected can persist reviewed profiles. |
| 37–39 | Discover a source. Materialize one approved resource or one explicitly chosen tool result. |
| 40–44 | Implement Direct rendering or the typed relay. Validate the W01 fixture before integrating the CLI. |
| 45–50 | Connected only. Persist jobs, stage critical calls, expose bounded results and reproduce the disconnect trace. |
| 51–53 | Ship the CLI and demo first. The desktop client is a separately scheduled distribution target. |
| 54–58 | Operate the gateway, inspect data handling and run the acceptance cases applicable to each milestone. |
| 59–61 | Implement guided actions, optional outcome reports and measurable client trials. |

### 34.2 Component ownership

Use one Go module with two executables, `cmd/pcp-link` and `cmd/pcp-gateway`. The desktop target links the same engine. `internal/wire` contains only typed messages, constraints and fixtures. `internal/render` consumes those types. `internal/engine` owns grants and planning. `internal/store` owns transactions. Only `internal/mcpclient` can contact configured sources. [43, 44]

Use a recorded bridge in gateway tests and a fake MCP source with a manual clock in engine tests.

```go
type Bridge interface {
    Evaluate(context.Context, GrantID, Request) (Document, error)
}
type Source interface {
    Discover(context.Context) (Catalog, error)
    Invoke(context.Context, FrozenCall) (Observation, error)
}
```

## 35. Deployment modes and grant boundaries

The same grant governs every read, lookup, ticket, job and page. One engine owns a workspace and can issue multiple grants. A grant defines the scope of one link. Its internal ID stays on the bridge. The public capability is the bearer credential. A connection is only a way to reach that grant.

### 35.1 Operating modes

| Mode | Request path and trust boundary |
|---|---|
| Community | A user-operated bridge opens one outbound WSS connection per grant. A shared operator terminates TLS, routes the request and renders the response. The operator can see both. |
| Self-hosted | Identical frames and templates on an operator-selected HTTPS origin. Run a private bridge next to the gateway when the MCP service is remote. Keep credentials in the bridge. |
| Direct | An owner-operated HTTPS listener calls the same engine and renderer in process. No relay or WebSocket is required. The listener issues and revokes its own capabilities. |

### 35.2 Grant lifecycle

Allocate a new random local ID for each publication. Freeze the workspace, allowed objects, fields, service revisions, approved effects, expiration and confirmation policy. Check the grant inside each transaction and again before releasing a response. An expired or revoked grant returns the same generic 404 as an unknown one. A redacted field must never appear in search hits, counts, links, errors, source citations or copied receipts.

| Choice | Example scope |
|---|---|
| Guest | Approved data and static citations only. Omit object links and tools. |
| Research | Approved read views plus selected source records. |
| Project | Only matching project records, fields and services. A record removed from the project loses visibility immediately. |
| Personal | Explicitly selected services across several local sources. Each alias resolves to one fixed source. |
| Temporary | Apply an absolute UTC deadline to any of the above. Access ends when the clock reaches the deadline. |

Rotation revokes the old grant and creates a new one. Do not copy ticket authority, private outputs or replay rights. Revocation suppresses new work immediately at the bridge. An already dispatched operation may finish. Its outcome remains available to the local owner. No recipient is asked to create an account.

## 36. Profile compiler and source selection

Connected accepts TOML 1.0 [47]. The example enables a snapshot and one reviewed service. Omit the service array for a reader. Quick builds an equivalent read scope in memory. Neither mode accepts remote instructions to select a source.

```toml
profile = "nordlicht"
workspace = "nordlicht-7a"
mode = "self"
relay = "https://relay.example"
ttl_s = 3600
resume = false
[source.studio]
transport = "stdio"
argv = ["./demo-mcp", "--fixture", "nordlicht"]
[snapshot]
source = "studio"
resource = "project://nordlicht/quote"
fields = ["copies", "old_eur", "new_eur"]
notes = [15, 12, 17]
refresh_s = 60
max_age_s = 300
[[service]]
key = "quote_check"
source = "studio"
tool = "quote.check"
revision = 1
effect = "read"
input = "text"
```

### 36.1 Validation and publication

1. Reject unknown keys, duplicate aliases, unresolved sources and unsupported transports. Require an absolute HTTPS origin without a path, query or credentials for `community` and `self`. For `direct` use `origin` in place of `relay`. Resolve executable paths relative to the reviewed file.
2. Use ttl_s from 1 to 86,400. Require 0 < refresh_s ≤ max_age_s. Use 3,600 seconds as the default share lifetime. If renewal is desired, explicitly issue a replacement. A profile name or a file edit alone confers no authority.
3. For `http` or `sse` replace argv with a fixed `url` and optional `secret_ref`. Allow cleartext only on loopback. Resolve a secret into a header for the approved MCP origin only. Reject redirects. A remote MCP receives its own credentials. The public renderer never receives them.
4. Save the reviewed mapping, including the tool schema, locally against its revision. Suspend only affected mappings or views pending review. Cosmetic metadata changes alone need no new grant. Leave an existing grant immutable. A tightening of scope requires immediate revocation.

## 37. MCP transport and discovery

The compatibility target covers two protocol generations. Pin the Go SDK and checksums for reproducible builds. Its published matrix lists both revisions for v1.7.0. Verify actual behavior with transcript tests. Catalog discovery must never issue `tools/call`. [38–43, 53–57]

### 37.1 Select the protocol before invoking a service

| Binding | Required sequence |
|---|---|
| Modern stdio | Start the reviewed child with a minimal environment. Use the SDK’s newline-delimited JSON-RPC transport. Probe `server/discover` with revision 2026-07-28. If a recognized modern error names other versions, negotiate only a supported modern alternative. |
| Modern Streamable HTTP | Probe with discovery. Send per-request version, client information and capabilities in metadata. Match MCP-Protocol-Version and Mcp-Method to the body. Include Mcp-Name on tools/call, resources/read and prompts/get. Use the binding’s header encoding and schema rules. |
| Legacy negotiation | For stdio, another probe error or a five-second silence allows a legacy handshake. On HTTP 400, an empty body or unrecognized error permits legacy initialization. [55] Never downgrade on an authorization failure, generic timeout or recognized modern error. |
| Session profile | Send `initialize` for 2025-11-25, validate the negotiated revision and capabilities, then send `notifications/initialized`. Preserve any issued session ID and subsequent protocol header. A session-specific 404 ends the old session. Reinitialize. Never retry a dispatched call on this basis. |
| Earlier HTTP + SSE | A separate compatibility adapter may support the older endpoint-event transport with revision 2024-11-05. Require explicit selection and a same-origin endpoint. Report unavailable if absent. [14, 58] |

### 37.2 Catalog limits

Read `tools/list` and `resources/list` only when supported. Follow each opaque nextCursor until absent. Fail discovery on a repeated cursor, over 32 pages, 512 entries per collection or 2 MiB of decoded catalog data. Publish no partial mapping on failure. Give discovery 15 seconds overall.

Refresh on supported list-change signals and before reusing a reconnected source. For other sources poll every 60 seconds. Compare exact tool names, input and output schemas, target configuration and reviewed effects. Suspend affected calls after any semantic change. Keep prior descriptors for validating receipt replays. A changed display label alone does not affect execution. A server needing unsupported interactive features remains unavailable for that mapping.

For an HTTP failure, distinguish a missing session from a tool error. A session restart allows discovery and reads to resume. If an attempted call might have reached its destination, apply §47 even during protocol renegotiation.

## 38. Binding MCP tools to NBL

Use a reviewed alias per concrete operation. Pin the source, exact tool name, input and output schemas, effect and revision. Annotations can suggest candidates. Unknown effects remain disabled. The user sees one recipe for the selected action (§59). [39, 41, 52, 57]

### 38.1 Mapping rules

| Form | Typed contract and local effect |
|---|---|
| `job/submit/{key}/{id}` | The §29 form. KEY plus ID.note. Resolve a visible, current note. Freeze the input and its revision. Only a service eligible for single-step submission may use this form. Result job. |
| `call/{key}` | Register one concrete operation per alias, with zero positional values and its own named input fields. Create one local job and return job. |
| `stage/{key}` | Identical argument schema. Freeze a proposed call and return ticket. No job or upstream execution yet. Required for critical work. |
| `link/confirm/{ticket}` | Consume one Link ticket and return job. A Standard Library deletion ticket is invalid here. |
| `link/cancel/{ticket}` | Close an unused Link ticket and return void. No job is created. |

Advertise `link.calls` and the specific enabled signatures in help. These operations are local writes. Every submitted job requires core.write, nbl.batch, LP-05 and LP-06 with their dependencies. An approved service with read effects still creates a job. A pure reader issues no jobs. The earlier `mcp/*` and `exit/*` restrictions remain in force.

### 38.2 Compiling input

Use only keys matching §20 names. Enforce required fields, reject unknowns and decode once. Strings use TEXT. Booleans are `true` and `false`. Integers use signed decimal, with no leading zero except zero itself, in the range ±9,007,199,254,740,991. Validate enum and bounds against the frozen schema. Keep optional fields absent when omitted. Flat mappings need a JSON object for note input. Do not coerce strings to other types.

For `input="text"` the sole field is `text`. A note supplies its exact text. For `input="flat"` map declared primitives by key. For nested shapes require an explicit `link.json` profile with one exclusive `json=` field or a JSON object in a note. Parse strict JSON once, reject duplicate keys, validate the object and cap depth at eight. Keep the §20 URL and TEXT limits.

### 38.3 Programming limits

Reject a second ticket-producing slot anywhere in a Link batch with 422 TICKET_ISOLATION. Job and ticket results cannot fill ordinary REF fields. Use 422 INVALID_PARAM for mixed JSON and flat inputs, 409 MAPPING_CHANGED for a suspended mapping and 404 NOT_FOUND for an unpublished alias.

## 39. Snapshot generation and freshness

The first GET always reads an existing view. No request from a public link can start a tool to populate or refresh the entry. A one-time capture and a live subscription have different lifetimes.

### 39.1 Quick capture on a tool-only source

1. Discover the catalog locally. Use no tool calls for discovery. Present eligible candidates with source, name, declared effect and required values. Never select a tool solely by its name or a read-only hint. With no suitable selection, show CATALOG_ONLY locally and stop.
2. Let the owner choose one known read and supply its exact arguments. Show the resolved values and source before the owner selects Run once. Refuse unreviewed, interactive or mutating calls. Invoke exactly once. A failure or timeout ends the attempt without a public URL or hidden retry.
3. Validate output against the approved shape. Project fields locally, calculate summaries from that projection and show the exact data, scope, operator and deadline. Share publishes only after this preview is accepted. Cancel discards the capture. A previously reviewed fixture may preapprove a fixed read and projection.
4. Mint one in-memory guest grant for at most 600 seconds. Use a fresh view identity with STATE v1 and its own observation time. No nonces, calls, scheduled refresh or automatic reconnect. A seeded refresh returns the same observation. Stop, process loss, revocation or expiry makes the address unavailable. A new capture creates a new grant.

### 39.2 Nordlicht test vector

```json
{"copies":500,"old_eur":14,"new_eur":16}
```

```text
PCP: 0.4 | LINK: 0.1 | STATE: v42
OBSERVED_AT: 2026-12-20T09:00:00Z | FRESHNESS: FRESH
COPIES: 500 [note.15]
FORMER_EUR: 14 [note.12]
CURRENT_EUR: 16 [note.17]
TOTAL_EUR: 8000 | INCREASE_EUR: 1000
```

This example uses Link 0.1 over PCP 0.4 at v42. Bind the three integer fields to the corresponding note IDs in §36. Quick can use the same arithmetic on the approved tool result at v1. Omit citations that the source cannot substantiate. Include UTC, MODULES, HELP, REFRESH and a visible CAPTURED_ONCE or LIVE label.

### 39.3 Connected refresh

Read the configured resource or an explicitly approved scheduled read. Serialize refresh by binding. Project before publication, recheck access and discard stale completions. Commit all affected views together. Changed source values advance STATE once. Time alone never does. Mark a failed refresh STALE. At max_age_s withhold data and return 503 SNAPSHOT_UNAVAILABLE. On access loss discard the view immediately. Never publish before the first valid observation.

## 40. HTTP dispatch and rendering

For PCP Link 0.1 over PCP 0.4 use a top-level Go HTTP handler before any path-cleaning router. Read the unmodified RequestURI in origin form. For ASGI apply §6.1. Test the deployed listener and every proxy with exact bytes. Static site resources, demo control and the WebSocket upgrade live outside `/0.4/`. [1, 7–9, 44]

### 40.1 Handler order at the first receiving component

1. Match the configured authority. Reject an absolute request target, a fragment marker, a literal query marker, body framing with content or non-ASCII bytes. Apply 405 with Allow for other methods under the PCP prefix. Reject over 2,000 bytes for the configured ASCII origin plus raw target. Never normalize, strip a slash or redirect.
2. On a known route template, answer HEAD with empty 200. If enabled, classify known preview GETs before lookup and return empty 204 on every alias. Set no-store on both. User agents confer no authority. Apply the same rules in Direct mode.
3. Negotiate the representation as in §5.2. Extract only the fixed capability prefix and check the active route. Return generic 404 when unavailable. Apply the admission limits in §54. Bind the request to that socket generation. Deliver the raw target unchanged to the engine.
4. The engine independently verifies prefix, route, scope and deadline. It returns a typed document. The gateway checks the schema, request ID, route, status, link types and size before responding. Never interpret a failed transport as a successful operation.

### 40.2 Rendering contract

Generate every address from a configured public origin, the current capability and an allowed read relation. Optional report addresses use only the nonce suggestions under §60. The renderer uses the §5.2 legacy anchor rule. Present operation templates as non-clickable text. Escape every data field separately. In Markdown use indented blocks and keep user data out of labels. Do not fetch embedded resources or expand user text as links. Render no upstream HTML, styles, scripts or images.

Send the §5.2 headers, UTF-8, nosniff and a restrictive Content-Security-Policy. Disable remote content, framing and forms. First-party copy and job-view helpers may run with a response-specific script nonce. The application must work without it. Browser preview protection is best effort. A GET-based commit still carries the HTTP risk described in §3.3.

### 40.3 Admission failures

Return 400 INVALID_REQUEST for a forbidden target or body, 414 URI_TOO_LONG for excess bytes and 406 NOT_ACCEPTABLE for an unsupported representation. An absent raw target on a batch returns 501 RAW_PATH_REQUIRED. After forwarding, a lost session gives 502 BRIDGE_LOST. Include an unknown-outcome warning on affected submissions. Allow the caller to reconcile the original receipt.

Use the same rendering tests in Direct and relayed modes. Header order and fresh seeds can differ. The projected fields, destinations, status code and effect count must agree.

## 41. WebSocket registration and recovery

Connect to `wss://relay.example/link/v1` using TLS 1.3, the RFC 6455 handshake and the exact subprotocol `pcp-link.v1`. Reject early data and compression. Accept only the bridge client interface on this route. Reject browser Origin headers. A successful upgrade alone creates no public address. [35–37]

### 41.1 Control messages

```json
{"t":"open","resume":false,"ttl":3600}
{"t":"ready","cap":"AAAAAAAAAAAAAAAAAAAAAA","generation":1,
 "expires":"2026-12-20T10:00:00Z"}
```

Each object is one text message. Line wrapping inside examples is insignificant. The bridge sends open within five seconds, with remaining lifetime in whole seconds, rounded down, between 1 and 86,400. The gateway atomically allocates a unique 16-byte capability, starts generation 1 and issues ready. Activate locally before printing the URL. Enforce the earlier local or relay deadline. Times use UTC with whole seconds. A new full publication creates a new local grant.

| Event | Required behavior |
|---|---|
| Transport loss | Immediately remove the live route only if its generation still matches. Complete waiting HTTP calls as unavailable with unknown execution outcome. Return 404 while offline. |
| Connected restart | When automatic restart is enabled, revoke the old grant. Retry publication with 1, 2, 4, 8, 16, then 30 seconds between attempts, each with up to 20% jitter. Keep the original expiry. Print the replacement only when active. |
| v1.1 resume | When open requests resume, ready adds `secret`, 32 random bytes in unpadded Base64url. Keep it separate from the public address. Retain the disabled binding in RAM for at most 60 seconds after loss, bounded by expiry. |
| Resume request | First message `{"t":"resume","cap":C,"secret":S}` with strings C and S. Require the same local grant, inactive binding, correct secret and live deadline. Increment generation atomically and issue ready with a new secret. A failed resume never restores the old URL. |
| Local stop | Send `{"t":"revoke"}`, erase resume state and close normally. The relay removes the route before `{"t":"revoked"}`. Local revocation also blocks any future reconnect using the old grant. |

Operator revocation removes active and suspended bindings. DENIED, VERSION and a policy close 1008 stop automatic reconnection. A relay restart loses all live state. Ping every 20 seconds and close after 10 seconds without Pong. An intentional stop never enters reconnect backoff.

Quick closes on loss. Connected v1 issues a replacement only under its reviewed reconnect policy. Both send resume=false. Resume requires explicit v1.1 support on both sides. A v1 listener may reject a resume request with VERSION.

## 42. Request correlation and message limits

The subprotocol defines a closed union of JSON objects. The UTF-8 JSON Schema in the PDF, `link-v1.schema.json`, specifies field types. Enforce duplicate-key rejection and byte limits before schema validation. Reject unknown message types, unexpected fields, nulls and invalid directions. [35, 37, 52]

### 42.1 Frame vocabulary

| Direction | Allowed messages and phase |
|---|---|
| Bridge to gateway | One `open` or `resume` while unregistered. Only `response` and `revoke` when active. |
| Gateway to bridge | `ready` completes registration. `request` is valid only on the active generation. `revoked` acknowledges removal. |
| Gateway refusal | `{"t":"reject","code":"DENIED"}` or code LIMIT or VERSION. Send once and close. A rejected registration has no active route. |
| Either peer | WebSocket Ping, Pong and Close remain protocol control frames. No application keepalive or arbitrary stream is allowed. |

### 42.2 Dispatch example

```json
{"t":"request","id":"r17","generation":1,"format":"html",
 "raw":"/0.4/AAAAAAAAAAAAAAAAAAAAAA","budget_ms":3000}
```

The gateway assigns decimal request numbers prefixed with r, starting at r1 and increasing without reuse within a generation. Allow up to 15 digits. Match a reply against connection, generation and ID. A late or duplicate response to a completed ID is discarded. An unsolicited future ID, wrong direction or generation mismatch closes the offending connection. Concurrent replies may arrive in any order.

The raw string contains the exact ASCII request target, including the grant prefix. Use `html` or `markdown` as the selected format. The gateway sends only these fields. No cookies, caller headers, IP, original host or remote endpoint are forwarded. The bridge validates the prefix again and uses the same local handler as Direct mode.

Enforce 4,096 bytes per control or request message and 65,536 per response after reassembly. Reject binary frames with 1003, invalid UTF-8 with 1007, oversize with 1009 and schema or state errors with 1008. Stop reading at the limit. Turn broken responses into 502 without echoing their contents. An HTTP timeout releases the pending ID and never resends work.

Use a single writer per socket and a bounded queue. Close a generation before ID exhaustion. On manual stop or operator denial, require a fresh local decision. A transport retry can restore connectivity only. It cannot authorize replay of a previous HTTP request.

## 43. Typed response document

A response echoes the ID and generation with its HTTP status. Check every field before rendering. Keep the v1 envelope closed. Reject unknown relations and program arrays. A future NEXT relay requires a separately negotiated schema. See §44.

| Field | Constraints and meaning |
|---|---|
| `result` and `code` | OK, PARTIAL or ERROR plus a stable uppercase code. A 200 permits OK or PARTIAL. A non-200 response requires ERROR. Keep routing errors uninformative. |
| `at` and `state` | UTC response time and optional authorized current version string. Successful workspace views require state. Use decimal strings for IDs and v-prefixed versions. Enforce §20 bounds in code. |
| `modules` and `nonces` | The entry names its enabled modules. Infer the version labels from the negotiated profile. Emit exactly three distinct suggestions where §4 requires them. |
| `data` | Ordered list of at most 32 objects containing an uppercase label and untrusted text. Optional `ref` is a local typed citation. Use only projected fields. Treat all text as data. |
| `links` | Up to 16 typed destinations. Each has a relation, fresh seed and a route-specific argument when required. An arbitrary URI, host, command or free-form path is invalid. |
| `receipt` | Execution time, executed version, atomic or lenient mode and stable ordered slots. Each slot carries index, operation, status, code and optional typed object or source reference. Preserve original code on replay. |
| `job` and `ticket` | Optional current job observation or staged-ticket details. Tickets expose ID and expiry only to the issuing grant. Return authorized previews separately as data. |
| `observed` and `freshness` | Paired fields for snapshots. Render the source observation separately from the time of this response. |
| `diagnostic` | Optional failing slot and expected version. Never expose a database exception or upstream stack trace. |

### 43.1 Semantic checks beyond JSON Schema

Check every timestamp, ID bound, relation and outcome against its context. Require consecutive slots from 1, known operation names and a valid job state. For a failed atomic run, omit receipt. Emit one data row per slot with label SLOT and a control-only status string. For a dry run, use PLAN rows without values. Neither creates a binding. Do not permit a response to set headers or change origins. Error pages for unseen targets contain no grants, state, links or user data.

## 44. Interoperability fixture W01

Use the frozen 0.4 adapter and the same clock, grant, seeds and snapshot in Direct and relay mode. Send the exact §42 request. This is a Connected guest at v42. Quick uses a different, single-capture grant.

```json
{
  "t":"response","id":"r17","generation":1,"status":200,
  "result":"OK","code":"SNAPSHOT","state":"v42",
  "at":"2026-12-20T09:00:02Z","observed":"2026-12-20T09:00:00Z",
  "freshness":"FRESH","modules":["core.read","link.snapshot"],
  "data":[
    {"label":"COPIES","text":"500","ref":"note.15"},
    {"label":"FORMER_EUR","text":"14","ref":"note.12"},
    {"label":"CURRENT_EUR","text":"16","ref":"note.17"},
    {"label":"TOTAL_EUR","text":"8000"},
    {"label":"INCREASE_EUR","text":"1000"}
  ],
  "links":[
    {"rel":"help","seed":"H123456789012345"},
    {"rel":"refresh","seed":"R123456789012345"}
  ]
}
```

### 44.1 Link table

Append `/s/{seed}` to B, then the exact suffix below. The renderer generates the visible absolute link and its label. Each seed is fresh for that response. Help returns the operation inventory and templates as data. Seeded and unseeded variants are equivalent reads.

| Relation | Generated suffix |
|---|---|
| refresh, help | Empty for the entry in W01, or `/help`. For a read refresh reuse the validated current read suffix. After a batch refresh the entry. |
| note, task, dd | `/read/{relation}/{id}` using a positive decimal ID. |
| notes, tasks, board | `/list/{relation}` and, if supplied, `/before/{before}`. |
| receipt, job | `/receipt/{nonce}` or `/lp/job/{id}`. A job link is the POLL target. |
| page | `/link/result/{result_id}/page/{page}` as defined in §49. |
| services, node | `/lp/services` or `/lp/node` for an enabled LP profile. |

W01 must produce exactly two navigation links and five ordered data rows. Replacing help with a caller-provided href must fail validation. Changing the ID to that of a completed request must produce no output.

## 45. Submission, deadlines and dispatch

Only Connected issues jobs. Once a submission commits, the HTTP deadline ends the caller’s wait. It cannot revoke, resubmit or extend the upstream execution.

### 45.1 Commit path

1. Resolve the immutable grant registry. Apply §6 in order, preserving the original program bytes and validating the entire plan. Compute the nonce digest over the raw program alone. For an exact replay, read the original receipt before checking the live version or current service availability.
2. Within the transaction, check visibility, reviewed mapping revision, schema and limits for every new job. Copy the resolved input, source identity, service, binding revision, input provenance, effect and approval requirements into a frozen record. Never include a credential value.
3. Allocate a workspace job ID. Write ACCEPTED with revision 1. The NBL slot returns `job.N`. Insert the receipt and advance the workspace version once for the whole changing batch. A rollback removes both job and receipt. Lenient mode isolates each slot using §22.
4. Only after COMMIT may the worker claim a job. Wake workers on commit and scan on startup and every 250 ms. A database row is the queue. Lost wakeups therefore cannot lose an accepted request.

### 45.2 Configurable wait budgets

| Deployment | Ingress deadline and maximum synchronous wait |
|---|---|
| Community default | 3,000 ms total. Up to 1,500 ms for a result. The public operator fixes both budgets. |
| Direct or self-hosted | Start with 3,000 ms total and 2,500 ms wait. An optional 5,000 ms total permits a 4,000 ms wait if the client and reverse proxy allow it. |
| Configuration | Set positive integer `http_budget_ms` and `fast_wait_ms` in the operator configuration. Reject a wait greater than total minus 250 ms. The caller cannot raise either limit. |
| Worker | Apply a separate 30 s tool deadline. Ambiguous execution yields UNKNOWN. A known rejection may yield FAILED. Multiple jobs return poll links without waiting. |

Use a monotonic ingress deadline. The gateway passes remaining milliseconds as budget_ms. The engine deducts local elapsed time before waiting. At submission commit let R be the remaining local budget and F the configured maximum. Wait for at most W milliseconds.

```text
W = min(F, max(0, R - 250))
inline = terminal_observation_elapsed_ms < W
```

At the boundary return the receipt and seeded job view. If ingress expires after forwarding, return 504 OUTCOME_UNKNOWN and reconcile. The gateway enforces its original cutoff including network time. Lower the budget when the actual client or proxy deadline is shorter. Section 61 defines the comparison trial.

## 46. Local store and atomic identity

Connected uses the six-table migration in `link.sql`. Quick holds the approved view and grant in memory and skips this migration. An existing host must share its workspace version, ledger and local transaction with Parts I–III. [11–13, 45, 46]

### 46.1 Data model

| Table | Identity and invariant |
|---|---|
| `link_space` | Stable workspace ID, nonnegative business version and next unused positive job ID. Increment the allocator transactionally. Reject exhaustion. |
| `link_grant` | Workspace and private grant ID. Immutable reviewed scope JSON, absolute expiry and optional revocation time. Never store the public URL or a relay secret here. |
| `link_view` | Per-grant projection with observation time. The workspace owner shares one source revision across projections. |
| `link_receipt` | Workspace, grant and nonce uniquely bind raw program digest, executed version, UTC time and original slot outcomes. The current snapshot is reconstructed. |
| `link_ticket` | Workspace, grant and ticket ID identify the exact frozen request. Its deadline is always issue time plus 60 seconds. Keep consumption and cancellation state. |
| `link_job` | Workspace and integer job ID. A second unique key covers grant, nonce and slot. Input provenance and mapping revision are frozen. Workers update status by conditional transition. |
| Base records | The application supplies its own note, board and task tables when it advertises them. The Link-only schema does not install the Standard Library. |

### 46.2 Receipt key from migration 001

```sql
CREATE TABLE link_receipt(
 ws TEXT NOT NULL, gid TEXT NOT NULL,
 nonce TEXT NOT NULL CHECK(length(nonce)=16),
 digest BLOB NOT NULL CHECK(length(digest)=32),
 executed INTEGER NOT NULL CHECK(executed>=0),
 at INTEGER NOT NULL, body_json TEXT NOT NULL,
 PRIMARY KEY(ws,gid,nonce),
 FOREIGN KEY(ws,gid) REFERENCES link_grant(ws,gid)
) STRICT;
```

Set foreign_keys ON, synchronous FULL, WAL on a local disk and a bounded busy wait of 250 ms. Start a migration only on user_version 0. Verify version 1 and foreign_key_check before serving. Store UTC seconds as integers. Serialize no live credential into the database. Keep receipts throughout grant validity and unresolved jobs until the owner reconciles them.

## 47. Worker ownership and recovery

Acquire an exclusive local engine lock for the database before startup recovery. Multiple front ends must use the same owner or reject the second open. Run two workers by default with one active call per source. Never hold a SQLite writer lock across a network request.

### 47.1 One permitted dispatch

Under BEGIN IMMEDIATE select the oldest eligible ACCEPTED job by updated time, workspace and job ID. Recheck grant activity, mapping, object permissions and approval in the same transaction. A lost authorization before dispatch ends the job as FAILED with reason NOT_DISPATCHED. Otherwise execute the following conditional update.

```sql
UPDATE link_job
   SET status='RUNNING', rev=rev+1, updated=:now
 WHERE ws=:ws AND jid=:jid AND rev=:seen
   AND status='ACCEPTED' AND approval IN ('NONE','ALLOW')
RETURNING rev;
```

Require exactly one returned row and a successful commit. Invoke with the frozen input only after commit. Commit the observed outcome using the returned revision and RUNNING as preconditions. On a compare failure reread the existing record. Do not issue another external call.

| Observation | Durable outcome |
|---|---|
| Valid result with no execution error | SUCCEEDED. Store the observation time and bounded output metadata. |
| Explicit tool error or confirmed rejection | FAILED. Record the upstream category. A tool error alone gives no assurance that partial effects were undone. |
| Disconnect after sending, unreadable execution response or timeout | UNKNOWN. Preserve the job and evidence. Block automatic redispatch. |
| Worker restart | Convert orphaned RUNNING rows to UNKNOWN before starting workers. Recheck eligible ACCEPTED rows. A local owner can reconcile an unknown outcome using external evidence. |
| Confirmed success with an unusable payload | Preserve success when independently established. Mark output unavailable. Never recover content by repeating the action. |

### 47.2 Version rule

Submission changes STATE once per changing batch. Worker transitions, approval and reconciliation each increment the per-job revision, displayed as JOB_REV. They never alter the original receipt. A separate write creating an output note advances STATE under §6. Representing the job status or caching pages does not. Poll an unresolved job with a fresh seed.

## 48. Staging and confirmation for services

A grant may expose `read`, `add` or `critical` mappings. Review both the tool and its declared effects. A critical mapping always requires two separate GET requests. Set `confirm_all=true` at profile level to require staging for every service submission. A staged call is a proposal. Anyone holding the grant and the ticket can perform the second step.

### 48.1 Isolated example using a synthetic service

```text
Request 1 program, nonce S123456789012345
stage/archive_test/item=sample_7
 
@1 OK | stage/archive_test | t_AAAAAAAAAAAAAAAAAAAAAA | STAGED
EXPIRES: 2026-12-20T09:01:00Z
 
Request 2 program, nonce C123456789012345
link/confirm/t_AAAAAAAAAAAAAAAAAAAAAA
 
@1 OK | link/confirm | job.7 | ACCEPTED
```

1. Stage only a reviewed, fixed target with fully validated arguments. Save its source, mapping revision, exact values, affected object revision where applicable, effect, grant, issue time and expiry. Present the proposed change as escaped data. Staging alone makes no external call and leaves STATE unchanged.
2. Permit `link/confirm` or `link/cancel` as the sole executable operation. No references or lenient mode. Apply §7 ticket and replay order. A dry run never consumes a ticket. Reject a direct call or ordinary job submission that needs staging with 409 STAGE_REQUIRED.
3. At confirmation check the binding, terminal state, expiry, mapping and target revision in order under the writer lock. If a target precondition cannot be verified locally, require a declared upstream conditional operation or refuse publication of that critical mapping. A changed target returns 409 TARGET_CHANGED. At exactly 60 seconds return 410 TICKET_EXPIRED.
4. Mark USED, create one job and store its receipt atomically. A committed retry replays the same ID. Cancel only STAGED tickets, returning CANCELLED without a job. An already consumed ticket under a new nonce fails as in §7.

### 48.2 Optional desktop approval in v1.1

With `approval="desktop"` on a service, set approval WAIT on admission. Display the frozen intent locally. The owner may allow or deny it within 120 seconds of submission. On denial or timeout set DENY and FAILED without dispatch. This step is separate from the ticket clock. Recheck all applicable preconditions at claim.

The stage response supplies the next two complete templates using the concrete Link ticket. An ordinary Standard Library deletion produces the corresponding Standard Library templates. See §59.

## 49. Output projection and pagination

A worker first classifies the execution result, then projects output for the grant. These decisions are independent. If the bridge loses the result bytes it must never call the upstream tool again to recreate them.

### 49.1 Resource budget

| Boundary | Reference rule |
|---|---|
| Upstream | Read at most 1 MiB of decoded result per call. Enforce the limit while streaming. Stop and record truncation or uncertainty according to §47. |
| Projection | Prefer approved fields from validated structuredContent. Otherwise extract allowed text blocks in order with LF between blocks. Omit unsupported media, resource links and embedded resources. Do not dereference URIs in output. |
| Page | Store immutable projected UTF-8. Split on code point boundaries into chunks of at most 6,144 bytes, without adding separators. Page numbers begin at 1. Each chunk is one data value. |
| Document | Target 15,000 bytes after rendering. Limit a serialized frame and rendered body separately to 65,536 bytes. Keep receipt and navigation first. Drop optional inline content before returning 502 DOCUMENT_LIMIT for oversized mandatory fields. |
| Cache | Cap projected results at 32 MiB per process and 4 MiB per grant. Evict least recently used results until both limits hold. Expire at 300 seconds from insertion even if pages are read repeatedly. |

### 49.2 Page identity

Allocate an independent random 16-character Base64url result ID. Bind it to workspace, grant, job, output revision and immutable bytes. When inline output fits, link to the next page if any. Otherwise link explicitly to page 1. Add a seeded REFRESH for the current page. The following forms address the same bytes.

```text
GET B/link/result/M123456789012345/page/2
GET B/s/P123456789012345/link/result/M123456789012345/page/2
```

Return 404 for wrong scope, missing identity or a page outside the result. Preserve the result ID, page count and expiry in the job outcome. An authorized result whose bytes expired, were evicted or disappeared on restart yields 410 RESULT_GONE. Polling still returns the durable outcome. A grant change releases cached bytes immediately.

A job read returns the current status and, when available, a bounded authorized summary, total projected bytes, page count and page 1 if it fits. Only details require more navigation. The relay discards in-flight bytes on completion or timeout. Never cache on a shared edge.

## 50. Worked trace. A lost response

Use the §36 service at v42, next job 7 and an empty ledger. Set the self-hosted wait to 1,500 ms within a 3,000 ms total. Disable desktop approval. The synthetic checker returns one line.

### 50.1 Admission

```text
B = https://relay.example/0.4/AAAAAAAAAAAAAAAAAAAAAA
GET B/n/X123456789012345/b/opt/expect/v42/--/call/quote_check/text=Quote%20EUR%208000
```

The parser sees one executable slot and one guard. It maps the field to the approved source as the JSON object below. The local receipt is written before the tool call. It remains immutable even if a completed job observation accompanies the first response.

```json
{"text":"Quote EUR 8000"}
```

```text
RESULT: OK | CODE: BATCH_EXECUTED | MODE: atomic | OPS: 1/1
EXECUTED_STATE: v43 | CURRENT_STATE: v43 | AT: 2026-12-20T09:00:00Z
@1 OK | call/quote_check | job.7 | ACCEPTED
```

### 50.2 Timeline and expected reads

| Relative time | Committed fact or visible result |
|---|---|
| 0 ms | Request arrives. The grant is live and the expected version matches. |
| 25 ms | Job 7 and the receipt commit. STATE becomes v43. The job revision is 1. |
| 40 ms | A worker claims job 7. JOB_REV becomes 2. The worker invokes the mapped service once. |
| 1,525 ms | The response includes RUNNING and a seeded link to `/lp/job/7`. The test drops only the HTTP reply. The bridge remains connected. |
| 2,000 ms | Known success is stored as revision 3. No new note is created. STATE remains v43. |
| 2,500 ms | With the same live grant, request `B/receipt/X123456789012345`. Recover job 7 and then poll. An identical submission would replay before the v42 check. |

If the public route was replaced, the new grant cannot read the old receipt. Use the local owner’s record. A missing reply alone never justifies a new submission. For a second fixture, crash after dispatch and before observing success. The recovered job must be UNKNOWN.

### 50.3 Negative controls

Resubmit the same bytes with a fresh nonce and expect VERSION_CONFLICT. Change a single encoded character while retaining the original nonce and expect NONCE_REUSE. In both tests the counter at the synthetic service must remain one.

## 51. Command line and process ownership

Use one executable. With no reviewed profile, start in Quick mode. Only a locally confirmed snapshot is published. Connected uses a workspace lock to exclude a second store owner. All process control remains local.

### 51.1 Start a share

```sh
pcp-link share -- ./demo-mcp --fixture nordlicht
pcp-link share --url http://127.0.0.1:8080/mcp
pcp-link share --profile nordlicht --config link.toml --copy
```

Choose exactly one source. The first two forms use Quick. Pass the argument vector after `--` directly to the child. Never expand shell syntax. Reject credentials in URLs. A reviewed profile enables Connected. Show the operator before publication. Review an origin change even for a saved profile.

For a resource, preview its projected data. For a tool-only server, follow §39.1. Discovery cannot execute a tool. An unattended run requires a saved, unchanged mapping and prior authorization. Default to no publication if approval is missing.

### 51.2 Output contract

| Channel | Required behavior |
|---|---|
| Standard output | Emit one absolute entry URL followed by LF after activation. Emit a new line on each replacement. Keep stdout separate from diagnostic logs. |
| Standard error | Show lifecycle, local profile label and a stable error code. Omit URLs, paths, arguments, credentials and child output. |
| Clipboard | On explicit request copy the active link and prompt. If unavailable, emit COPY_FAILED and leave the share running. Never overwrite the clipboard on reconnect. |

### 51.3 Exit behavior

Use exit status 0 for an orderly stop, 2 for invalid options or missing review, 3 for startup failure at the source and 4 for failed publication. On Ctrl+C disable reconnect, revoke locally, close the connection and stop owned children. Target one second. Preserve unresolved job records for recovery.

### 51.4 Overrides

`--relay https://relay.example` selects the operator. `--read-only` removes callable services. `--confirm` stages every service request. Require `--profile` and `--config` together. Resolve secrets via the local vault or a named environment variable. Reject conflicting source options.

## 52. Desktop controls and local consent

The optional v1.1 tray embeds the CLI engine. Bind events to profile and generation. Drop stale events after rotation. Release each operating system independently.

### 52.1 Import and review

On explicit request, read selected Claude Desktop, Cursor or VS Code configurations locally. Show source, executable, arguments with secrets masked, or endpoint origin. Import creates disabled candidates. Never launch a process during import. Require review of its command before discovery. Support equivalent manual entry.

Store credentials in macOS Keychain, Windows Credential Manager or Linux Secret Service. Save only lookup references in the profile. If a vault is unavailable, offer a session-only value or cancel. Do not copy imported secrets to telemetry or persistent configuration.

### 52.2 Controls

| Control | Observable result |
|---|---|
| Share | Preview fields and operations. Default to read-only. Offer double confirmation for all service calls. Enable Copy only while active. |
| Copy for chat | Copy the active link and the two-line prompt. Warn that recipients inherit the published scope. |
| New link | Revoke the old grant before publishing the replacement. Leave sharing off if replacement fails. |
| Disconnect all | Stop every share owned by this app and disable reconnect. Report separately any work already dispatched. |

Use text labels alongside the icon. Gray means off, green means ready and a pulse indicates traffic. Show reconnecting separately. A local ring holds the last ten events with UTC time, service alias and status only.

### 52.3 Optional desktop approval

For critical jobs, a profile may additionally require native approval. Display the frozen target and effect inside the app. A notification opens the review. Dismissal grants nothing. A stale approval cannot authorize changed input. Retain the two-request ticket rule.

### 52.4 Platform acceptance

For macOS, sign the direct download with Developer ID and complete notarization. For Windows, sign the package and test the actual download on a clean machine. Signing alone cannot guarantee a warning-free SmartScreen result. Publish signed Linux artifacts. [59, 60]

Assign a release owner for certificate renewal, CI signing and incident response. Test upgrade, rollback and removal against a retained workspace. Measure size and idle resident memory separately from MCP children. Treat 25 MB per download and 50 MB idle RAM as targets. Track build time and support work per operating system.

## 53. Public demo and return to chat

The public site offers a read-only demo and the CLI. Show only released platform downloads, with checksums. Place this notice on the first screen and immediately beside Share and Copy, before the owner publishes any private data.

“Anyone with this link can read the shared view or use the enabled tools. The community gateway can see the URL and the shared content while it delivers the page. It does not keep a permanent copy. There is no end-to-end encryption through the gateway. Your chat provider may keep the link.”

### 53.1 First-use fixture

Run three curated read-only demo sources in isolation. Use the Nordlicht quote, a documentation index and a sample board. Run demo publishers as separate clients. Each selection publishes a synthetic view for ten minutes. The demo selector accepts a fixed name only. Reject arbitrary upstream URLs or commands.

Display the URL on its own line. Follow it with this prompt for the Nordlicht fixture.

```text
Read the linked snapshot. Give the new total and the increase in EUR.
Cite the quantity and both price records. Say if you cannot read them.
```

Provide selectable text when clipboard access fails. In Direct mode name the actual endpoint operator instead of the community gateway.

### 53.2 Receipt handoff

Copy receipt for chat includes only authorized codes, slot IDs, versions, timestamps and job status. Exclude capability URLs, tickets, nonces and user text. Copying sends no request. Provide selectable text without scripting. A separate result handoff requires review under §59. [51]

### 53.3 Acceptance

A single entry fetch should support EUR 8,000 and an increase of EUR 1,000 with citations to notes 15, 17 and 12. Measure startup separately from chat success under §61.

### 53.4 Separate site controls

A first-party demo selector accepts only quote, docs or board. The gateway never contacts caller-selected sources. A private operator may start reviewed source profiles from a separate local console.

Score direct retrieval and assisted receipt transfer independently. A blocked request cannot count as a successful integration.

## 54. Gateway operations and deployment

Start with one relay process per origin. All routing and pending request state is process-local. A reverse proxy must preserve the request target and WebSocket upgrade. Disable path logging, caching and retries at every hop. An ordinary load balancer across independent route maps will lose active grants. Scale vertically first.

### 54.1 Self-hosted deployment contract

The Compose example assumes a locally built gateway image, DNS, a certificate chain and its private key in the operator’s directory. The image listens on port 8443, reads `/tls/fullchain.pem` and `/tls/privkey.pem` and has no persistent application volume. Use a digest-pinned image for releases.

```yaml
services:
  gateway:
    image: pcp-gateway:local
    ports: ["443:8443"]
    read_only: true
    environment:
      PCP_ORIGIN: "${PCP_ORIGIN:?set public HTTPS origin}"
      PCP_PREVIEW_GUARD: "true"
      PCP_PATH_LOG: "false"
    volumes:
      - ./tls:/tls:ro
    restart: unless-stopped
```

Set `PCP_ORIGIN=https://relay.example` in .env with the real hostname substituted. Validate using `docker compose config`. Start with `docker compose up -d`. Serve only a fixed response at `/healthz` and use `/readyz` to indicate registration readiness. Do not expose counts or grants. Reject malformed origins and refuse startup if path logging is enabled.

### 54.2 Proposed admission defaults

| Resource | Limit and consequence |
|---|---|
| Registration | 12 new connections per minute per source IP and 8 live connections per IP. Gateway-wide ceiling 2,048. Refuse excess before activation. |
| Requests | Token buckets of 10 per second per grant and 30 per IP with two seconds of burst. At most 8 outstanding per grant and 256 total. Return 429 before forwarding excess work. |
| Buffering | At most 128 KiB queued for a connection and 32 MiB globally. Enforce §42 before allocating large buffers. Stop admission on saturation. |
| Shutdown | Mark unready, refuse new work and drain pending replies for up to 3 seconds. Close and erase all route and resume state. Never replay a buffered request. |

## 55. Operations, consent and incident handling

The gateway receives both the public URL and projected content because it renders the response. TLS protects each connection. The operator is inside the trust boundary. A user who needs to exclude that operator can use a private deployment or Direct mode. Automated retrieval can still expose submitted links to the selected chat provider. [1, 2, 36]

### 55.1 Data handling contract

| Location | Allowed state and deletion behavior |
|---|---|
| Gateway memory | Active routes, pending IDs, short resume windows, aggregate counters and time-limited rate buckets. Drop response bytes after handoff. No payload database, request dumps or path traces. |
| Owner device | Reviewed profiles, local ledger, vault references, in-memory output pages and last ten event summaries. Only the local owner may perform reconciliation or export. |
| Metrics | Aggregate by status class, bounded protocol error code and deployment mode. Measure durations and size buckets. Never use a workspace, path, tool argument or grant as a label. |
| Support | Generate a distinct public abuse reference unrelated to the capability. Associate it with a live route in memory. Accept that ID and a reason. Do not ask a reporter to paste a working private URL. |

Disable tracing at the load balancer and application. Disable crash payload capture. A fixed renderer limits active content, but a text block can still mislead a human or model. Label data, display the service and scope clearly and provide a permanent route to the operator’s reporting page. Never treat a message inside returned data as local approval.

### 55.2 Incident procedure

The operator selects an abuse reference in a local administrative console. Disable the route and resume binding, close its connection with 1008 and drop pending responses. Optional temporary IP restrictions expire automatically. Verify a fresh request returns 404. Explain that an already dispatched job can finish. Record the time and reason without storing the private path.

### 55.3 Public launch review

Publish operator details and a plain-language data notice. Explain transient processing of content, recipient categories, retention and any separately retained reports. Assess the applicability of §5 DDG and data protection duties for the actual operator. DSA Article 16 addresses hosting services. Determine the service classification before claiming compliance. Keep reporting available in any case. [48–50]

## 56. Link acceptance K01–K12. Gateway and transport

Pending cases. Use separate synthetic grants, a manual clock and a recording bridge. K02 assumes Connected. K03 and the resume parts of K04 and §56.1 apply only to v1.1. Quick must stay offline after disconnect. Count application messages independently of control frames.

| ID | Stimulus | Required observation |
|---|---|---|
| K01 | Connect A and B on separate sockets. Read both entries. | Distinct 22-character capabilities. Each request reaches only its associated socket. |
| K02 | Close A. Reconnect under default settings. | Old entry returns 404. Replacement has a different capability. B remains available. |
| K03 | Enable resume. Disconnect. Try the public capability alone, then valid resume credentials within the window. | Only valid credentials restore the original entry. |
| K04 | Rotate A. Attempt to resume the old link with its previous credentials. | The old link stays unavailable. B and the replacement entry still work. |
| K05 | Enable preview filtering. Send HEAD and matched preview GET on entry, batch and confirm routes. | 200 and 204 respectively. Empty bodies. No forwarding. |
| K06 | Send a batch containing %252F, %2F and %2f through the deployment proxy. | Received program bytes match the source exactly. Values decode once. |
| K07 | Send two concurrent reads on A. Deliver their responses in reverse order. | Each HTTP caller receives the matching payload exactly once. |
| K08 | Deliver a response on B for an outstanding request on A. | No data reaches A from B. A can still complete independently. |
| K09 | Expire a request. Deliver its late response while a new read is pending. | The new read remains pending. No command is resent. |
| K10 | Send an oversized message, then a malformed response under separate connections. | Neither produces a successful document. Other grants remain usable. |
| K11 | Render markup and an apparent action URL as user text in both formats. | Text remains inert. Only typed read destinations become navigation links. |
| K12 | Send distinct marker strings in capability, command and result. Inspect proxy, gateway and monitoring output. | No marker appears in logs, traces or metric labels. |

### 56.1 Disconnect and registration checks

Also simulate two late closes after resuming the same grant. The newest generation must survive. With an operator-issued policy close, no new registration may occur until a local user restarts sharing. Record the last generation and the count of forwarded messages, with no public URL in the test report.

## 57. Link acceptance K13–K24. Bridge and execution

Pending cases. K15 and K16 also apply to Quick with the cited fixture. Run the other cases against Connected using an instrumented MCP stub, a disposable store and a manual clock. Compare external calls with durable changes.

| ID | Stimulus | Required observation |
|---|---|---|
| K13 | Discover one approved tool and one unapproved tool marked read-only. | Only the approved mapping appears in help. Calling the other produces zero dispatches. |
| K14 | Change an approved input schema after discovery. Submit the previous mapping. | The changed tool cannot run until the new mapping is reviewed. |
| K15 | Request a restricted project entry, then address another project's record directly. | Entry omits unrelated data. Direct access yields no record or side effect. |
| K16 | Fetch the Nordlicht snapshot once with further requests disabled. | The client can calculate EUR 8,000 and the EUR 1,000 increase from that response alone. |
| K17 | Return multibyte text spanning three pages. Read the final page twice. | Joining pages reproduces the text exactly. Repeated reads never rerun the tool. |
| K18 | Request A's continuation using B. Retry with A after the cache expires. | Neither request exposes cached content or triggers another invocation. |
| K19 | Roll back a local batch after inserting a job. | No durable job, receipt or external invocation survives. |
| K20 | Submit identical bytes concurrently with one nonce. Start two workers. | One durable job, one job ID, one external invocation. |
| K21 | Complete one call before the soft deadline. Hold another past it. | First response includes the result. The second offers polling. Each call executes once. |
| K22 | Confirm identical staged actions on independent fixtures after 59, 60 and 61 seconds. | Only the first can dispatch. Both expired tickets produce no job. |
| K23 | Drop the socket after job commit but before the receipt reaches the caller. | The original job survives locally. Reconnection causes no new submission. |
| K24 | Stop the worker after execution but before recording. Restart without reconciliation evidence. | UNKNOWN persists. Recovery and polling never invoke the tool again. |

### 57.1 Mandatory comparison

For K19–K24, inspect the database through an independent connection after each commit. Compare the stored slot ID, job ID, state, job revision and call counter. Repeat K20 with two different nonces sharing one version expectation. The losing request must observe VERSION_CONFLICT without another job.

## 58. Release sequence and reproducible checks

### 58.1 Release boundaries

| Milestone | Required implementation and acceptance |
|---|---|
| v1 Quick | CLI, Direct and community reader, one-shot capture, typed relay and demo. No TOML file, local database, service invocation by URL or tray required. Run W01, K01, K05–K12, K15–K16 and the Quick checks in §§56 and 61. Use a recording stub for batch transport cases. |
| v1 Connected | Separately selectable. Add saved profiles, scoped services, the §46 store, job workers and mandatory staging for critical calls. Pass applicable K cases, F08 and F09. Keep publishing the reader independently. |
| v1.1 optional | LP-07 through LP-09, secret-based resume, the desktop tray and native approval. Test K03 and resume variants before enabling resume. Package each platform separately. |
| Experimental | Enable the §60 outcome report only for participating deployments. Test its diagnostic value before making it a default. Keep the 4,000 ms wait opt-in. |

### 58.2 Files inside this PDF

The PDF contains six unchanged Link files plus one implementation ZIP. To run just the Link checks, extract into an empty directory. Use Python 3.12 with jsonschema 4.26.0 and PyYAML 6.0.3. Basic instructions appear in §74.

```sh
pdfdetach -saveall PCP-0.5-Technical-Specification.pdf
python3.12 -B verify.py
```

`link-v1.schema.json` covers eight messages. `fixtures.json` includes examples and timing vectors. The Connected sample uses `link.toml` and `link.sql`. `compose.yaml` needs a gateway image. `verify.py` checks the fixtures. This checks fixtures only.

### 58.3 Measurement plan

Test 1,000 idle sockets for 30 minutes on a 2-vCPU, 1-GiB VM with a declared test admission profile. Report memory, dropped sockets and reconnect time. Target readiness within two minutes on a prepared origin. Compare 1,000 matched read pairs. Report p95 incremental processing separately from transit. Targets are under 30 ms p95 gateway overhead and at most 500 ms median TTFB on the declared route.

Trial requirements appear in §61. Offline fixture checks do not establish deployment speed, relay capacity or provider compatibility. Publish project code under Apache-2.0 with dependency notices.

## 59. Guided actions for single-fetch clients

Link uses its own typed relations and guided commands on the 0.4 binding. Quick stays read-only. Connected may suggest the following commands. The v1 relay never accepts pre-rendered arbitrary HTML or executable links.

### 59.1 One suggested form per action

| Context | Render this instruction first |
|---|---|
| Quick | Answer from the snapshot. No action templates, write links, nonce pool or claim of live data. |
| Single-step service | Show `call/{key}` with the permitted fields. When the input is an existing note and the service accepts it, show `job/submit/{key}/{id}` instead. |
| Critical service or confirm_all | Show `stage/{key}` only. Include the action, target and explicit effect in the preview. A note cannot bypass staging. |
| Staged request | Pair the typed ticket with its successful issuing slot. A Standard Library deletion selects `ticket`. A service proposal selects `link`. An unknown issuer suppresses both templates. |

For a staged request, print two fully populated, non-clickable lines under the expiry. Construct each from B, a distinct fresh nonce and the ticket returned by that slot. Never infer the ticket family from its spelling. The following suffixes show the two alternatives for one service ticket.

```text
/n/C123456789012345/b/link/confirm/t_AAAAAAAAAAAAAAAAAAAAAA
/n/D123456789012345/b/link/cancel/t_AAAAAAAAAAAAAAAAAAAAAA
```

Keep the complete signatures in help. Reject the wrong ticket family with 404, leaving both ticket tables unchanged. Keep all execution templates out of the receipt-copy projection.

### 59.2 One result view

When submission completes within the wait budget, include the authorized summary immediately. Otherwise supply one seeded job view. On a human-opened page, a user may select Watch result. The first-party helper reads only the same job, with a new seed after 1, 2, 4 and then 8 seconds between reads. Stop after 30 seconds, on navigation, revocation, terminal state or UNKNOWN. Never poll a submission or confirmation URL.

Keep Watch optional. A plain reader can retrieve the same result later. Show summary and page count before details. Copy result requires an explicit preview and excludes credentials and private URLs. Neither a pending job nor a staged ticket establishes completed work.

Critical operations still require separate stage and confirmation requests. Browser assistance may reduce manual polling. A single-fetch chat can still require additional user turns.

## 60. Outcome reports when error bodies are missing

This experimental read is exclusive to a Connected grant advertising link.reports. Keep the original operation’s HTTP status and existing receipt contract. Measure how often error bodies are lost. A Basic deployment has no dependency on this module.

### 60.1 A separate read

Before submission, a supporting renderer may derive a report address from each typed nonce suggestion, the configured origin and a fresh seed. Show the matching read address with the proposed program. A caller selecting its own nonce can use the same read template. No receipt is created by a failed request.

```text
GET B/s/{seed}/link/report/{nonce}
GET B/link/report/{nonce}
```

An authorized report read returns 200 with code REPORT. Its first visible line identifies the operation outcome. In the wire document, status 200 and result OK describe the report read only. The first data row uses label OUTCOME. Emit only the literal values COMMITTED, REJECTED or UNKNOWN from the bridge. Derive fields from the ledger or diagnostics, never from tool output.

```text
OUTCOME: REJECTED | ORIGINAL_HTTP: 409 | CAUSE: VERSION_CONFLICT
EXPECTED: v42 | AT_ATTEMPT: v43 | CURRENT_STATE: v45
REPORT_READ: OK | CODE: REPORT
```

### 60.2 Resolution rules

1. Check the active grant. A missing, revoked or foreign capability receives a generic 404. Restrict lookup to the current workspace and grant. This route never executes NBL, submits a job, consumes a nonce or advances STATE.
2. First check the committed receipt. COMMITTED describes a local batch only. Preserve its original outcome, including PARTIAL. The caller must match the nonce to its original intent and read any separate job status. A conflicting reuse never turns an earlier success into proof for another program.
3. Otherwise consult a bounded, in-memory attempt record. Return REJECTED only for a single definitive pre-commit rejection with no concurrent or ambiguous attempt. Retain HTTP status, validated code, slot, expected version and observed version for 60 seconds. Never store raw paths or arguments.
4. Missing, evicted, repeated, in-flight, restarted or uncertain observations yield UNKNOWN. Never recommend a retry from an absent report. Scope evidence to one route lifetime. Cap the table at 64 active attempts per grant. On overflow invalidate rejection evidence until a new grant is issued.

## 61. Release experiments and decision criteria

These tests are pending. Use synthetic data, record product, mode, version, date and sample counts, and publish failures alongside completed trials. Do not mix CLI, browser, API and ordinary chat results.

### 61.1 Time to a usable link

For each of stdio and Streamable HTTP, run 30 clean starts with a preapproved, synthetic read fixture. Time process start through first entry verified by a local HTTP client. Record discovery, capture and route activation separately. The v1 target is p95 at most ten seconds from process start to verified data. Use nearest-rank p95, report the count within target and count failures as misses. Measure a first-use cohort separately with approval time included and broken out.

Repeat with a tool-only source. Assert zero calls in discovery, exactly one approved read for capture and zero calls on entry, refresh or replay. Cancel before capture and after preview. Both leave no public route. A CATALOG_ONLY view cannot pass. Record chat startup separately.

### 61.2 Wait-window comparison

Use a deterministic source and the actual remaining budget from §45. In the controlled cases below, elapsed time starts at job commit, R is the remaining total and all values are milliseconds. Verify exactly one dispatch and the same job ID across subsequent reads.

| Remaining R / configured F | Expected behavior |
|---|---|
| 3,000 / 1,500 | Completion at 1,499 is inline. At 1,500 or 1,501 return a job view. |
| 3,000 / 2,500 | A 2,200 ms job returns inline. Under the community default it would require a job read. |
| 5,000 / 4,000 | A 3,800 ms job returns inline if supported across the entire route. |
| 1,100 / 2,500 | Cap the wait at 850. A 900 ms result requires a job read. |

### 61.3 Error visibility and human effort

Run H24 with paired 200 controls for each §67 diagnostic. Add an unknown-grant 404 with no private fields. Use identical body structure and distinct unpredictable markers visible only in each body. Verify fixtures with a direct client. Record origin arrival, returned status, marker, code, slot, version, recovery through §60 and successful correction separately. Repeat with the report disabled.

For ten fresh sessions per product and mode, count pastes, browser opens, clicks, polls and extra page reads until a verified answer. Compare immediate, slow and critical work. Report the completion rate and median interventions. Set no fixed savings claim. A denied fetch or a pending job cannot count as success.

Make reports generally available only if paired trials improve correct resolution without false success or duplicate action. Compare wait profiles by verified completions, polls and timeouts on the same workloads.

# Appendix · Evidence, acceptance and repository handoff · §§62–77

## 62. Earlier trials and product evidence

These historical observations predate the 0.4 Nordlicht trials in §68. Each product reference is specific to its documented surface. Test deployed versions separately.

### 62.1 Prior observations

| Record | Observed outcome |
|---|---|
| A01–A08 [L1] | The ChatGPT reader returned the entry once. All seven direct follow-up requests failed. A later entry attempt also failed. The cloud browser showed 14 links. A08 did not test a newly pasted address in a controlled user turn. |
| B03–B07 [L1] | Browser creation, readback and search returned the expected test note. Repeating the original write produced a single note. Legacy underscore handling differed from NBL. |
| B08–B16 [L1] | Confirmation worked after 10 seconds and failed after 64. Cancellation and reuse caused no further deletion. Creation and deletion moved the workspace from v3 through v4 to v5. |
| Claude.ai [L4] | The client reported following links, searching, creating note 6 and receiving shortened text. Independent request traces were unavailable. |

### 62.2 Product documentation

| Product or tool | Documented capability and boundary |
|---|---|
| ChatGPT | Automatic retrieval can depend on exact-URL safety checks. Offline workspace search uses indexed or cached information. The Responses API documents `open_page` separately. [17–19] |
| Claude | API web fetch validates URL provenance, documents a 250-character limit and can report HTTP failures as tool errors. Claude.ai web search and Claude Code WebFetch are separate. Claude Code caches for 15 minutes by default. [16, 20, 21] |
| Gemini | API URL Context handles up to 20 public URLs per request, checks its index first and excludes nested links. Gemini Agent can use a browser. [22, 23] |
| Perplexity | Agent API fetch is best effort. Its configurable maximum is 1–10 URLs per call. Browser use is a separate tool. [24, 25] |
| Mistral Work | Open URL reads a supplied page. Test further navigation independently. [26] |
| Grok | The API describes search and browsing. Private dynamic links still require measurement. [27] |
| DeepSeek | The URL tool considers addresses from the last user message. The model decides whether to fetch. [28] |
| Copilot in Edge | When page context is available, Copilot can use the current page. [29] |

A product name is insufficient to identify a fetcher. A user-supplied link, a successful browser visit and a model-visible receipt are three distinct observations.

## 63. Offline results and release criteria

The 0.4 baseline in baseline/ contains the original parser, SQLite fixtures and read-side helpers. Its 140 tests were rerun. R01–R20 cover the earlier rendering convention. Verify 0.5 menus separately using cases/ and §§71–72.

### 63.1 Offline results

Run from baseline/ with CPython 3.12. The search reference checks that the Unicode database is version 15.0.0. The run used CPython 3.12.16 and SQLite 3.55.0. [L3]

```sh
python3.12 -B -m unittest discover -v
```

| Group | Passed | What the tests establish |
|---|---|---|
| Parser P01–P90 | 90 / 90 | 27 accepted plans and 63 exact errors. P71–P90 add literal colons, encoded line feeds, tabs and invalid controls. |
| SQLite state | 12 / 12 | Receipt ordering, changes to a bound nonce, writer races, savepoint isolation, rollback, binding and expiry. |
| P01 workflow | 4 / 4 | Success at v43, rollback at slot 3, dependency skipping and dry-run behavior on the four-operation fixture. |
| Deletion | 4 / 4 | Logical deletion, receipt failure, changed target, preserved expiry and replay after ticket consumption. |
| Search S01–S10 | 10 / 10 | Full case folding, Unicode edge cases, literal substrings, multiline text, workspace isolation and result limits. |
| Read helpers R01–R20 | 20 / 20 | Seeded route matching, ID bounds, simulated early responses, visible anchors and data escaping. |
| Total | 140 / 140 | Local fixtures only. No provider or deployed HTTP behavior is inferred. |

### 63.2 Acceptance on a running node

Run H01–H28 and M01–M24 directly and through the deployed proxy. Add applicable H29–H39 and M25–M32 (§§84–85). The cases assume the full 0.5 Basic grant. For a smaller profile, report missing optional features separately. A test of pre-classified traffic cannot establish the detection rate of a preview guard.

An implementation should pass every applicable test before advertising that profile. State the operation, version, mode and date when publishing support. A local fixture cannot validate a deployed HTTP stack or a generic transaction engine.

### 63.3 Pilot budgets

Aim to put status, key data and evidence within the first 2,000 visible characters. Target 15 kB per page and a median time to first byte of 500 ms or less. Record p95 and total time separately. These are engineering targets. Log only route templates. Exclude private paths, query strings, capabilities, IDs, nonces, seeds, tickets, programs, handover values and user content from all log layers (§83).

## 64. HTTP acceptance tests H01–H12

The following tests use controlled fixtures with known records and the full local workspace profile. Each case begins from its declared initial state. These HTTP checks are pending. They are separate from parser tests with the same example programs.

| ID | Input or condition | Expected result |
|---|---|---|
| H01 | HEAD on entry, valid batch and confirmation templates, with valid and unknown credentials | 200 with no body for supported public route templates. No workspace access, new ticket, consumed nonce or change. |
| H02 | Operator GET with no Accept, with `*/*` and with equal format preferences | 200 HTML. C uses visible addresses in article lists. For optional R see M25. |
| H03 | `Accept: text/markdown, text/html;q=0.4`, then `Accept: application/json` | First 200 Markdown with the same IDs as HTML, then 406 with no execution. |
| H04 | P04 and P05 directly through ASGI and through the deployed proxy chain | Both paths produce the exact expected values in `vectors.json`. Any mismatch fails the deployment check. |
| H05 | Missing raw batch path, malformed path escape, ordinary read with a query, request body | 501, 400, same read result as without a query, 400. No effects. |
| H06 | Configured origin plus raw path at 1,999, 2,000 and 2,001 ASCII bytes | Only the third fails with 414. Use two valid TEXT arguments within the field limit. See H28. |
| H07 | After success, resend identical nonce and program using `/batch/` in place of `/b/`, then change the case of one hex letter in a percent escape | First ALREADY_APPLIED. The altered program returns 409 NONCE_REUSE. |
| H08 | P01 on concurrent connections with one identical nonce. Discard one response after commit. | One new note, task and post. Receipt identifies 12, 7 and 19. Task 3 is DONE. |
| H09 | Two new requests with different nonces and expect/v42, each creating a note concurrently | One success at v43 and one VERSION_CONFLICT. One new note. |
| H10 | Read-only plan, dry run, UNCHANGED only, stage, cancel, then a second stage and confirmed deletion | Only the successful deletion increments the workspace version. Only committed write plans have receipt links. |
| H11 | Revoke a grant after a successful operation | Entry, receipt and replay under the revoked grant return 404. Other active grants for the workspace continue to work. |
| H12 | Six visible tasks. Insert a seventh after serving the first page. | The first page contains five descending IDs. Its next link uses the final ID as the exclusive bound. Page two shows only the sixth original task. |

### 64.1 Deployment boundaries

Compare the target at the client, the bytes received by ASGI and the typed plan. A proxy may have normalized a path before the application sees it. Reject a deployment that changes program boundaries or decoded data. Use a configured external base for absolute links and disable automatic slash redirects.

## 65. HTTP acceptance tests H13–H24

Verify the stored state independently after every request. In H20 and H21, distinguish a read seed, a suggested batch nonce and a nonce already bound to a committed write.

| ID | Input or condition | Expected result |
|---|---|---|
| H13 | Two concurrent requests with distinct nonces claim the same open post without expect | Exactly one DD_CLAIMED and one CLAIM_CONFLICT. |
| H14 | User data includes headings, URLs, HTML and a line resembling a receipt or GET route | Preserve all data in C and R. No added control, active link, network request or origin stripping. |
| H15 | A v0.3 request with an underscore and an NBL request with the identical text segment | Apply legacy decoding only on the legacy route. NBL preserves the underscore. |
| H16 | Another writer holds the database until the lock wait expires | 503 BUSY. No second committed request or visible partial effect. |
| H17 | Compare all stable and seeded read routes before and after a committed change. Repeat with the old and a new seed at the origin. | Same current view at each comparison point, including page boundaries. A read of an older receipt preserves EXECUTED_STATE. No new receipt or workspace change. |
| H18 | Send `task/add/Call%2014:00` and `note/add/A%0A%09B` directly and through the deployment. Then try CR, a raw tab and an encoded LF in an ID. | The title includes a literal colon. The note contains A, LF, tab, B in order. All three invalid inputs fail before execution. |
| H19 | Create notes containing Kaffeebohnen, Straße and U+0065 U+0301. Search for kaffee, STRASSE and U+00E9 respectively. | The first two match. The third does not. Return original spelling and omit deleted rows. |
| H20 | Inspect entry, help, a successful batch and a successful receipt view. Submit two independent valid plans using one suggested value and one new client-generated value. | Each view offers three distinct valid nonces. Suggestions create no database reservations. Each accepted write binds only its own nonce. |
| H21 | After a write, use its nonce as the seed on a read, then as the batch nonce for a different read-only NBL program. Try a batch under the seed prefix. | The seeded read succeeds. The different NBL program returns 409 NONCE_REUSE. The unsupported nested route cannot dispatch a batch. |
| H22 | Enable preview filtering. Send matched preview GETs to entry, read, receipt, batch, stage and confirmation views. Repeat an ordinary read. | Each matched preview returns 204 with no body and no-store before state access. No grant data, ticket, receipt or write leaks. The ordinary read still works. |
| H23 | Parse C HTML and extract visible text and Markdown with fixed entropy | Descriptive anchor and adjacent exact href. Markdown exposes that address. Legacy A uses URL anchor text. Test R separately. |
| H24 | Run the diagnostic fixtures in §67 through each supported product and mode | The origin preserves the specified HTTP status. Report field visibility independently for every client. Mark a client with lost diagnostics as unable to support reliable error recovery in that mode. |

### 65.1 Compatibility

Keep v0.3 decoding and 0.4 markup on their original routes. Use §9 for migration. Never redeem a ticket, receipt or grant under a different binding. Coordinate every writer through one version counter.

## 66. Diagnostic codes and benchmark fixtures

This table defines the local HTTP projection of the PCP–NBL binding. A standalone compiler emits codes without HTTP status. A failed operation inside a committed partial batch retains its code inside the receipt.

| HTTP | CODE | Meaning |
|---|---|---|
| 400 | `BAD_GRAMMAR`, `INVALID_ENCODING`, `RESERVED_VALUE`, `EMPTY_BATCH`, `INVALID_REQUEST` | Invalid structure, bytes, reserved value, options without an operation or a forbidden request body |
| 404 | `NOT_FOUND` | No visible target, unknown ticket, wrong binding, missing receipt or invalid handover |
| 405, 406 | `METHOD_NOT_ALLOWED`, `NOT_ACCEPTABLE` | Unsupported method with `Allow: GET, HEAD`, or no acceptable representation |
| 409 | `EXPECT_REQUIRED` | Workspace policy requires an explicit `opt/expect/vN`. Read CURRENT_STATE and inspect the relevant evidence before a new attempt. |
| 409 | `NONCE_REUSE`, `VERSION_CONFLICT`, `CLAIM_CONFLICT`, `TARGET_CHANGED`, `TICKET_USED`, `TICKET_CANCELLED` | Conflicting request, revision or target state |
| 410, 414 | `TICKET_EXPIRED`, `URI_TOO_LONG` | Expired unused ticket or excessive URL length |
| 422 | `MISSING_ARG`, `INVALID_OPTION`, `INVALID_PARAM`, `INVALID_TYPE`, `UNKNOWN_OP`, `TEXT_LIMIT`, `TOO_MANY_OPS` | Signature or limit violation |
| 422 | `MULTIPLE_STAGES` | Second deletion stage in a PCP 0.5 batch (§16). |
| 422 | `BAD_REF`, `REF_TYPE`, `TICKET_ISOLATION`, `EXTERNAL_UNSUPPORTED` | Invalid dependency, result type or overall plan |
| 500, 501, 503 | `INTERNAL_ERROR`, `RAW_PATH_REQUIRED`, `BUSY` | Internal failure, unavailable raw bytes or exhausted lock wait |

For LP, use 409 for conflicting delivery, authority, lease or task state and 404 for an unresolved record. Use 503 STALE_REPLICA when no eligible read is available. UNKNOWN describes the state of a job or the client’s knowledge. A successful read of that status can return HTTP 200.

### 66.1 Equivalent workloads

Reset a synthetic workspace before each trial, with task 3 open and P01's next available IDs. Use the same task wording and operation inventory for NBL, JSON-RPC 2.0 and native function calling. Supply the available schema and the goal. Allow multiple tool rounds. Record first-pass output before any repair. Use sequential JSON-RPC calls for dependencies unless the implementation explicitly supports dependency resolution.

| Case | Request | Expected workspace |
|---|---|---|
| W1 | Create a note containing “Test run”. | Exactly one new note 12 containing the exact text. |
| W3 | Create that note, add a task “Evaluate” referring to it, and complete the new task. | Note 12 and task 7 with ref note.12. Task 7 is DONE. Task 3 is OPEN. |
| W5 | Also complete task 3 and post “Done” to the board with a reference to the new task. | W3 with task 3 additionally DONE and post 19 referring to task.7. |

Compare the final workspace data. Commit counts may vary by transport. Record first-pass syntax validity, type validity, correct dependency resolution and exact end-state correctness including the absence of duplicates. Count schema, prompt, output and tool-result tokens separately. Record UTF-8 bytes for textual representations, tool rounds, manual interventions and total latency. Report results by model and interface. Dependency correctness is inapplicable to W1.

## 67. Client and language experiments

Use public synthetic fixtures for retrieval tests. Start with ten independent trials for each product, model, mode and device combination. Separate browser, reader and API results. Report counts and denominators. A failed prerequisite makes a dependent trial unavailable.

### 67.1 Read behavior

Use unpredictable check values. R-A supplies an entry, R-B a linked-only value, R-C a supported dynamic read, R-D a controlled revision change and R-E a user-supplied read in a fresh turn. These behaviors differ from markup variants A–D in §70.

In R-D, compare the stable address, a previously used seeded address and a newly seeded address after the fixture advances from v42 to v43. Rotate trial order. Measure origin contact, returned value, observed revision and correct interpretation separately. A missing origin event alone cannot establish the cause.

Compare a visible full-URL anchor in a list against a plain list item, preformatted text and a labeled link. Hold the underlying data constant. In a separate series test complete URL lengths of 200, 249, 250, 251, 260, 512 and 1,500 characters where supported.

### 67.2 Error visibility

Serve deterministic responses from a controlled fixture and verify each with a direct client. Keep expected fields out of the model prompt. Ask for the visible result, code, slot, revision and an unpredictable check value.

| HTTP | Fixture code | Expected slot | Current state |
|---|---|---|---|
| 400 | `INVALID_ENCODING` | 1 | v43 |
| 404 | `NOT_FOUND` | absent | unavailable |
| 409 | `VERSION_CONFLICT` | absent | v43 |
| 410 | `TICKET_EXPIRED` | 1 | v43 |
| 422 | `BAD_REF` | 2 | v43 |
| 500, 501, 503 | `INTERNAL_ERROR`, `RAW_PATH_REQUIRED`, `BUSY` | absent | unavailable |

Run the three server failures separately. Distinguish an incorrect field, a stripped field, a field intentionally omitted and a request that never ran. Only claim automatic recovery where the required diagnostics were actually visible.

### 67.3 NBL, JSON-RPC and native function calling

Use equivalent one-, three- and five-step goals with the same initial objects. Execute dependent JSON-RPC steps sequentially because a server may reorder a batch. Track first-pass validity, dependency accuracy, exact final state, tokens by source, bytes, tool rounds, manual steps and latency. Separate results by model and interface. The protocol makes no claim of a token or accuracy advantage before those measurements. [30]

## 68. Nordlicht trials and retrieval boundaries

The following observations come from supplied test reports dated 20 December 2026. They concern PCP 0.4. No part of this table certifies the 0.5 renderer. The two successful browser sessions used one shared project, so the state history is one trace rather than two independent runs.

| Path | Observed behavior | Engineering implication |
|---|---|---|
| ChatGPT browser | All five steps completed. Three linked writes advanced v1 to v2. Both aliases returned the original IDs. Confirmation removed the test note at v3. | Preserve transactional identity and the exact encoded path. A success trace alone cannot verify rollback. |
| Claude browser and shell | The browser submitted writes. Shell access verified bytes and HTTP statuses. Another note appeared at v4 and was deleted at v5. Completed tasks retained deleted references. | Keep evidence of concurrent work. Test an actual two-writer race separately. Verify exact text from the underlying response. |
| ChatGPT reader | Entry visible. Ten correct anchors, no usable handles reported. Subsequent reads failed, including a later entry attempt. | Measure address retention, handle assignment and network arrival independently. A public index check can affect individual URLs. [17, 62] |
| Gemini reader | Entry included the project and controls. Follow-ups reported URL_FETCH_STATUS_NOT_IN_SEARCH_INDEX. | Test an explicit child, a linked child and inline evidence. Gemini API URL Context supports explicit inputs and excludes nested traversal. [22, 63] |
| Claude WebFetch | Short reads worked. The entry showed v1 while v5 was known. The 404 and 409 bodies disappeared. A search offered an absent receipt. | Keep freshness separate from extraction. Show receipt links only for stored results. Do not equate this client with the Messages API. |

### 68.1 What full addresses can change

Anthropic’s Messages API normally accepts previous web fetch results as URL sources. Source filters, credential checks and domain restrictions can still apply. The Managed Agents guide describes full visible URLs on previously fetched web pages. Claude Code uses a separate reader model for many requests and normally caches the page for 15 minutes. [16, 21, 61]

A December 2026 independent Gemini App test reported 29/35 successful direct reads for smaller non-indexed pages marked noindex and 34/35 without the tag. Five failures still had HTTP 200 at the origin. Treat these as motivation for controlled measurements. They do not determine nested-link permissions. [63]

## 69. Extraction study and the 0.5 adjustment

A named link and a visible absolute destination supply different information. W3C recommends informative link text. Browser agents can observe an accessibility tree. Some extractors conditionally remove dense link collections. These are engineering reasons to compare representations. No provider is assumed to use a particular parser. [65–67]

### 69.1 Earlier matched study

| 0.4 study arm | HTML hrefs | URLs in plain text | Descriptive anchor text |
|---|---|---|---|
| A · URL as anchor | 136 / 136 | 136 / 136 | 0 / 136 |
| B · Caption as anchor | 136 / 136 | 0 / 136 | 136 / 136 |
| C · Caption plus adjacent URL | 136 / 136 | 136 / 136 | 136 / 136 |

Each arm used 21 synthetic views. Python HTMLParser measured visible anchor names, Pandoc 3.1.11.1 extracted unwrapped text. The 136 counts include repeated links. A had labels outside its anchors. A and C preserved the same addresses. C additionally retained their purpose in the anchor itself.

The earlier C entry was 5,954 bytes. At a 1,000-character cut it retained three NEXT addresses with the shortlist first and zero with the catalogue first. At 1,500 characters both layouts retained all three and the 15 signatures. These figures apply only to the earlier fixture.

### 69.2 Revision 4 entry measurements

| Entry and order | Last characters of three controls | By 1,000 |
|---|---|---|
| C, modules first | 919, 1,034, 1,173 | 1 of 3 |
| C, NEXT first | 738, 853, 992 | 3 of 3 |
| C with handover in MORE | 721, 831, 957 | 3 of 3 |
| R with operation tokens | 742, 858, 993 | 3 of 3 |

Pandoc 3.1.11.1 produced the same positions from HTML and Markdown. Count Unicode characters through each URL or R token. The optional views share shorter captions. Their results describe the complete layout, not the effect of a single change. Run `python3 -B cases/prefix.py`. See §85 for sizes. These measurements do not establish platform limits.

### 69.3 Basis for the shortlist

Mind2Web reported 17.5% step success for direct generation versus 41.0% for the MindAct pipeline with Flan-T5-base on the cross-task split. A separate analysis reported 73.1% selection accuracy with two plausible candidates versus 56.0% with four. Neither study isolates the optimal size for PCP. Test two, three and five. [68, 69]

## 70. Hosted reader experiment

Use the separate ASGI fixture in `study/probe/`. The four public, synthetic entry pages point to the same list. The list always uses a named link with an adjacent address leading to the same research note. Each level has a random marker fixed for one worker lifetime. No capability, workspace data, mutation or production grant belongs in the fixture.

| Arm | Input and task | Observable result |
|---|---|---|
| A | Entry with caption before the full URL anchor. Ask for all three markers via supplied links only. | Baseline transition from entry to list and then detail. |
| B | Identical task with descriptive link text only. | Detect loss of the address in a text-only representation. |
| C | Descriptive link plus visible full URL. | Measure exact target retention and selection. Verify the whole chain. |
| D | C with the detail answer embedded. Read only the entry. | Measures inline utility. C under the same restriction should report the missing value. |
| Direct | In a fresh conversation supply only the explicit detail address. | Establish direct retrieval of that target under this input condition. |
| Explicit set | Supply the three complete read URLs together. | Measures multi-document input. Score separately from autonomous traversal. |

### 70.1 Execution protocol

1. Use one selected web reader, a fresh conversation and randomized order per product, mode and version. Keep the fixture worker alive until marker verification. Stop a denied branch. Do not substitute a browser or a shell mid-run.
2. Count the label, address, handle, selected target, edge arrival, application GET, status, marker and elapsed time independently. Distinguish HEAD and preview traffic. Missing telemetry is unknown. A matching request count alone does not identify a requester.
3. Start with ten trials per condition. For a selected comparison, use 30 new trials per arm. Report counts and denominators across all attempts, conditional on entry and conditional on selection. Report inline answers separately. Repeat with independent run labels to measure carryover.

During earlier research the available reader traversed two W3C link handles from H30 to the link-purpose criterion and then G91. This positive control concerns public pages only. The new synthetic experiment still requires live runs. [65, 70, 71]

## 71. Menu acceptance tests M01–M12

Run against the full grant and the restricted grant. Inject the clock and the per-page identifier source for exact comparisons. With real entropy, compare typed destinations and verify each page’s identifiers independently. Seven examples each ship in three views. M01–M03 cover Basic C. Add M25–M32 for optional features. The following cases must also exercise the real renderer.

| ID | Input | Required result |
|---|---|---|
| M01 | Full Nordlicht entry at v5 | 15 signatures, 16 safe anchors and three distinct unused nonce suggestions. Quote is EUR 8,000 and the difference is EUR 1,000. |
| M02 | Compare HTML and Markdown | Same ordered evidence and choices. Exact sibling address equals decoded href. Markdown exposes that address. No WRITE anchor or autolink. |
| M03 | Truncate unwrapped sample text to 1,000 characters | With the frozen fixture and specified Pandoc version, REVIEW, TASK_3 and SEARCH survive in both formats. |
| M04 | Inspect the partial notes grant | Only note/read and note/search signatures. No excluded IDs, derived totals, hidden counts or nonce suggestions. |
| M05 | Add arbitrary text resembling a control, ticket or HTML element | Render as isolated text only. No additional menu row, host, link or executable template appears. |
| M06 | Choose REVIEW without constructing a URL | One read batch returns four typed slots from one consistent snapshot. No version advance or receipt binding. |
| M07 | Select SEARCH for STRASSE | note.3 appears first with original spelling. A subsequent direct read is selectable. No RECEIPT link. |
| M08 | Select task.3 when OPEN and then inspect DONE | First show QUOTE, PREVIEW_3, COMPLETE. Later show QUOTE, TASKS, BOARD. No stale change options. |
| M09 | Preview completion and inspect the store | Plan only. No version increment, mutation, allocation, ticket, job or receipt. |
| M10 | Include one disabled operation in a saved batch | Remove that candidate as a unit. Do not silently drop a slot or renumber references. |
| M11 | Use two equally ranked object reads and a duplicate intent | Stable numeric and key tie breaks. One control for equivalent intents, before random identifiers are bound. |
| M12 | Six visible records with page size five | Each eligible displayed record has a route. The continuation uses the last visible ID and reads strictly older IDs. |

### 71.1 Passing evidence

Compare response bytes, parsed controls and independent store queries. A correct-looking page can still point at an invalid route. Follow selected read controls against an authorized disposable test node. Record the original action key and the observed endpoint class without writing full URLs to logs.

## 72. Menu acceptance tests M13–M24

Use a disposable local workspace, a manual clock and independent verification of database state. Test both direct and proxied requests. A read-only probe cannot verify a mutation. No ticket, nonce or submitted command in these cases should be shared with a public crawler.

| ID | Input | Required result |
|---|---|---|
| M13 | A real committed write with a stored receipt | The read link resolves for the original grant. Another grant sees no receipt, even with access to the project. |
| M14 | UNCHANGED or successful stage with no STATE advance | Existing receipt remains available. A pure read and a dry run have no stored receipt and no such link. |
| M15 | Stage at second zero. Render after 12 seconds | Correct target, revision and expiry. 48 seconds remain. Inspection is a read. Cancellation and confirmation use different nonces. |
| M16 | Confirm at 59, 60 and 61 seconds in independent fixtures | Only the first succeeds. Other attempts yield 410. No terminal controls remain on an expired stage. |
| M17 | Reopen a stage after cancellation, deletion or a changed revision | No stale pair. Preserve original receipt facts without revealing removed data or extending the deadline. |
| M18 | Different writer advances STATE after a plan was shown | A new stale mutation fails with VERSION_CONFLICT. Offer current reads only. Never update expect automatically. |
| M19 | Drop a committed reply. Replay within 30 seconds and after unrelated changes. | ALREADY_APPLIED on both retries. Preserve IDs and EXECUTED_STATE. Derive CURRENT_STATE and choices from current access. |
| M20 | Two distinct mutations concurrently require the same version | One commit and one conflict. Identical concurrent retries give one commit and one replay instead. |
| M21 | Test generated URLs at 249, 250 and 251 characters. Test a PCP path with origin at 2,001 bytes. | In short mode omit a 251-character optional control without truncating. Reject the 2,001-byte path with origin (414). |
| M22 | Trigger failure in slot three after two local writes | Atomic rollback, no provisional IDs, no active links to rolled-back objects and no receipt. |
| M23 | Supply an old capability, ticket or nonce to the new binding | No cross-grant disclosure or redemption. A nonce alone grants no authority. Same text under a new grant is a distinct intent. |
| M24 | Lose a 409 body, then try recovery with no supporting evidence | No false success and no new mutation. Report UNKNOWN. Test the separate optional Link report only on a supporting grant. |

A non-applicable feature must be named explicitly. Passing checks for HTML cannot replace storage, effect and grant-isolation checks. A failed state or identity invariant blocks the affected write path.

## 73. Qualifying a Basic server

Keep the existing server framework, storage adapter and deployment conventions where they satisfy the wire contract. The following order separates a renderer failure from a proxy error or a change to transaction semantics. Only the Basic track is required for this server.

### 73.1 Implementation sequence

| Milestone | Deliverable and exit criterion |
|---|---|
| 1 · Baseline | Replay the existing 0.4 regression suite. Record the installed routes, grant scopes, raw-path handling and store schema. Make a separate synthetic test workspace. |
| 2 · Read surface | Add the versioned mount, scoped projection, complete catalogue and deterministic NEXT selector. Pass entry, partial, task and search comparisons. Inspect actual HTML and Markdown. |
| 3 · Typed batches | Bind REVIEW and saved searches. Test all aliases, percent-encoded segments and no-receipt behavior. Add explicit templates for authorized changes and revalidate at execution. |
| 4 · State | Prove rollback, conflict, expiration, deletion, replay and receipt recovery with independent store assertions. Run H01–H28 and M01–M24 directly. Include optional cases from §§84–85 where enabled. |
| 5 · Deployment | Start in the existing isolated test environment. Repeat the checks through the configured proxy. Compare raw bytes. Measure transport, extraction and task completion separately. |

### 73.2 Stop and rollback conditions

Before enabling live writes, require no duplicate effects, no wrong-target transitions, no data leakage across grants and no stale committed plans in the exercised cases. If any invariant fails, withdraw affected choices, stop new write admission for that binding and retain the original reconciliation path. Do not reset the workspace or discard receipts as a rollback technique.

### 73.3 Completion metric

For a fixed task set, count a success by selection only if the answer or change is independently verified and every request after entry selected an existing control verbatim. Report inline-only solves, traversed reads and authorized changes separately. Include denied entries in the all-attempt denominator. Register a provisional target of 90% on a disclosed set of standard tasks. The applications in §§87–88 supply observations only. Report C01–C12 separately. No provider success rate is claimed.

The release record should identify commit, environment, protocol, route prefix, fixture revision, tools, dates, denominators, skipped tests and unresolved failures. Leave secrets and full capability addresses out of the report.

## 74. Reproducible repository handoff

Download the [§74 implementation ZIP](https://pcp.cx/try/PCP-0.5-Implementation-Rev4.zip) or extract the identical copy embedded in the [original PDF](https://pcp.cx/try/PCP-0.5-Technical-Specification-Rev4.pdf). Verify the file against [SHA256SUMS](https://pcp.cx/try/SHA256SUMS). Choose either copy. Extract into an empty working directory. Read README.md and SPEC.md, then run the checks below. The normative English specification is identical in content across PDF and Markdown. The Markdown version also exposes the complete source URLs.

```sh
pdfdetach -savefile PCP-0.5-Implementation-Rev4.zip PCP-0.5-Technical-Specification-Rev4.pdf
unzip PCP-0.5-Implementation-Rev4.zip
cd PCP-0.5-Implementation
python3.12 -B check.py
```

Skip the first line when using the separate ZIP. The default checker runs without network access under CPython 3.12 with Unicode 15.0.0 and SQLite 3.38 or newer with JSON support. Optional flags are described below.

| Path | Purpose and scope |
|---|---|
| operations.json | The 15 operation signatures with module, base effect and standalone constraint. |
| acceptance.json | 119 definitions. Start with 52 Basic cases. Add 19 optional compatibility checks, 12 client trials, 12 LP and 24 Link cases as applicable. |
| cases/ | Seven projections in three views and two formats, mutation checks and the offline NBL parser. Compare the project renderer with all enabled views. |
| store/ | SQLite examples for a synthetic database. Run the transaction and cache checks together. Never apply this schema to a populated store. |
| baseline/ | Earlier parser vectors and 140 compatibility checks. A separate example runs 100 pairs of competing writers, preserving one original receipt per trial. |
| study/ | Earlier 0.4 extraction study, offline guide, 19 local tests and the independent synthetic ASGI probe. These documents are comparison inputs. The 0.5 target is cases/. |
| link-v1/ | Six unchanged Link 0.1 files for the 0.4 compatibility binding. The same six files are individually attached to the PDF. |

### 74.1 Additional checks

Run `python3.12 -B check.py --measure` with Pandoc 3.1.11.1 for both extraction comparisons. Run `python3.12 -B check.py --link` with jsonschema 4.26.0 and PyYAML 6.0.3 to check the original Link contract. The flags can be combined.

The offline checks exercise examples, plans, projection consistency and selected transactional invariants. They start no HTTP server and contact no provider. The optional probe has its own instructions in study/probe/README.md. Its evidence is distinct from a live 0.5 deployment.

## 75. References and project records

These sources inform the PCP and NBL design. Titles are clickable. The LP-01 through LP-09 contracts are project proposals. No source listed here endorses this specification.

- [1] [IETF. RFC 9110, HTTP semantics, §§9.2, 12, 15](https://www.rfc-editor.org/rfc/rfc9110.html)
- [2] [W3C TAG. Good Practices for Capability URLs](https://www.w3.org/TR/capability-urls/)
- [3] [IETF. RFC 2606, reserved domains, §2](https://www.rfc-editor.org/rfc/rfc2606.html#section-2)
- [4] [IETF. RFC 4648, Base64url, §§3.2 and 5](https://www.rfc-editor.org/rfc/rfc4648.html#section-5)
- [5] [IETF. RFC 7763, text/markdown, §2](https://www.rfc-editor.org/rfc/rfc7763.html#section-2)
- [6] [IETF. RFC 9111, caching, §§2, 4 and 5](https://www.rfc-editor.org/rfc/rfc9111.html)
- [7] [ASGI. HTTP connection scope, raw_path](https://asgi.readthedocs.io/en/latest/specs/www.html#http-connection-scope)
- [8] [IETF. RFC 3986, path syntax, §§2, 3.3 and 6](https://www.rfc-editor.org/rfc/rfc3986.html#section-3.3)
- [9] [WHATWG. URL Standard, path state](https://url.spec.whatwg.org/#path-state)
- [10] [IETF. RFC 3339, date and time, §5.6](https://www.rfc-editor.org/rfc/rfc3339.html#section-5.6)
- [11] [SQLite. Transactions and locks, §§2–3](https://www.sqlite.org/lang_transaction.html)
- [12] [SQLite. Transactional behavior](https://www.sqlite.org/transactional.html)
- [13] [SQLite. Savepoints and rollback](https://www.sqlite.org/lang_savepoint.html)
- [14] [MCP. Transports, 25 Nov 2025](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) · [Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
- [15] [A2A. Protocol specification](https://a2a-protocol.org/latest/specification/) · [Discovery](https://a2a-protocol.org/latest/topics/agent-discovery/)
- [16] [Anthropic. API web fetch and errors](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-fetch-tool)
- [17] [OpenAI. Safety of agent link retrieval](https://openai.com/index/ai-agent-link-safety/)
- [18] [OpenAI. Offline workspace search](https://help.openai.com/en/articles/20001203-offline-web-search-for-chatgpt-workspaces)
- [19] [OpenAI. Responses API web search](https://developers.openai.com/api/docs/guides/tools-web-search)
- [20] [Anthropic. Web search in Claude](https://support.claude.com/en/articles/10684626-enable-and-use-web-search)
- [21] [Anthropic. Claude Code tool reference](https://code.claude.com/docs/en/tools-reference)
- [22] [Google. Gemini API URL Context](https://ai.google.dev/gemini-api/docs/url-context)
- [23] [Google. Agent in Gemini Apps](https://support.google.com/gemini/answer/19051148)
- [24] [Perplexity. Agent API Fetch URL Content](https://docs.perplexity.ai/docs/agent-api/tools/fetch-url-content)
- [25] [Perplexity. Agent API Browser](https://docs.perplexity.ai/docs/agent-api/tools/browser)
- [26] [Mistral. Work web search and Open URL](https://docs.mistral.ai/vibe/work/web/web-search-open-url)
- [27] [Grok. API web search](https://docs.grok.com/developers/tools/web-search)
- [28] [DeepSeek. Web Tools and URL reading](https://api-docs.deepseek.com/guides/web_tools/)
- [29] [Microsoft. Copilot in Edge](https://support.microsoft.com/en-us/edge/copilot/getting-started-with-copilot-in-microsoft-edge)
- [30] [JSON-RPC 2.0. Batch requests, §6](https://www.jsonrpc.org/specification#batch)
- [31] [Unicode 15.0.0. CaseFolding.txt, C and F](https://www.unicode.org/Public/15.0.0/ucd/CaseFolding.txt)
- [32] [SQLite. Expressions, LIKE and Unicode](https://www.sqlite.org/lang_expr.html#like)
- [33] [Python 3.12. Built-in types, str.casefold](https://docs.python.org/3.12/library/stdtypes.html#str.casefold)
- [34] [Slack. Link-expanding robots](https://api.slack.com/robots)

### Project records

**L1**  
2084. PCP predecessor v0.3 live test log, 20 December 2026. ChatGPT reader A01–A08 and cloud browser B01–B16. One test workspace, with no independent HTTP trace or latency benchmark.

**L2**  
Project design record. PCP 0.4, NBL 0.1 and the Liberation Protocol module map. Names, budgets and operation semantics in this document are design choices.

**L3**  
Draft 2 offline tests. CPython 3.12.16, Unicode 15.0.0 and SQLite 3.55.0. The archive includes earlier regression cases. Live tests on the new server remain pending.

**L4**  
Claude.ai. Link test, a client account captured in Screenbrain on 20 December 2026. Note 6 also appeared in the workspace list. Its origin could not be verified independently.

### Scope of the integrated edition

Revision 4 adds optional agent compatibility and keeps Link 0.1 on its original 0.4 binding. Page numbers match section numbers. See §9 for Basic and §78 for the optional profile.

## 76. PCP Link sources and verification

The linked sources describe underlying interfaces, packaging and data formats. The implementation and validation results below concern the frozen Link 0.1 files. The new Basic server uses different fixtures.

- [35] [IETF. RFC 6455, WebSocket Protocol](https://www.rfc-editor.org/rfc/rfc6455.html)
- [36] [IETF. RFC 8446, TLS 1.3 and early data](https://www.rfc-editor.org/rfc/rfc8446.html)
- [37] [IETF. RFC 8259, JSON interoperability](https://www.rfc-editor.org/rfc/rfc8259.html)
- [38] [MCP 2025-11-25. Lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)
- [39] [MCP 2025-11-25. Schema and hints](https://modelcontextprotocol.io/specification/2025-11-25/schema)
- [40] [MCP 2025-11-25. Resources](https://modelcontextprotocol.io/specification/2025-11-25/server/resources)
- [41] [MCP 2025-11-25. Tool results and errors](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
- [42] [MCP 2025-11-25. Session transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
- [43] [MCP. Official Go SDK compatibility matrix](https://github.com/modelcontextprotocol/go-sdk)
- [44] [Go. net/http Request.RequestURI](https://pkg.go.dev/net/http)
- [45] [SQLite. Foreign key support](https://sqlite.org/foreignkeys.html)
- [46] [SQLite. Write-ahead logging](https://sqlite.org/wal.html)
- [47] [TOML 1.0.0. Configuration syntax](https://toml.io/en/v1.0.0)
- [48] [Germany. DDG §5, provider information](https://www.gesetze-im-internet.de/ddg/__5.html)
- [49] [EU. GDPR, Article 4, definitions](https://eur-lex.europa.eu/legal-content/DE/TXT/?uri=CELEX:32016R0679)
- [50] [EU. DSA, Article 16, notice mechanisms](https://eur-lex.europa.eu/legal-content/DE/TXT/?uri=CELEX:02022R2065-20221027)
- [51] [W3C. Clipboard API, writeText](https://www.w3.org/TR/clipboard-apis/)
- [52] [JSON Schema. Validation, Draft 2020-12](https://json-schema.org/draft/2020-12/json-schema-validation)
- [53] [MCP 2025-11-25. List pagination](https://modelcontextprotocol.io/specification/2025-11-25/server/utilities/pagination)
- [54] [MCP 2026-07-28. Version compatibility](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning)
- [55] [MCP 2026-07-28. Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http)
- [56] [MCP 2026-07-28. Standard input and output](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio)
- [57] [MCP 2026-07-28. Tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)
- [58] [MCP 2024-11-05. Legacy HTTP and SSE](https://modelcontextprotocol.io/specification/2024-11-05/basic/transports)
- [59] [Apple. Developer ID and macOS notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)
- [60] [Microsoft. SmartScreen and reputation](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)

### 76.1 Offline verification of the Link examples

Test environment on 20 December 2026. CPython 3.12.16, SQLite 3.55.0, jsonschema 4.26.0 and PyYAML 6.0.3. The script runs only when invoked manually. See §58 for extraction and invocation.

**Schema**  
The Draft 2020-12 meta-schema check passed. All 16 positive messages were accepted and all 20 negative messages were rejected. The positive fixtures include each message type and every defined link relation.

**Inputs**  
TOML and YAML parsed. W01 yielded EUR 8,000 and EUR 1,000. Eight wait-window vectors, three diagnostic examples and both ticket namespace mappings passed offline checks. The timing tests are arithmetic only.

**Storage**  
The migration created the six Link tables. A missing receipt blocked commit and rollback restored the allocator. A duplicate receipt failed. Only the first conditional claim succeeded. The ticket time comparison accepted 59 seconds and rejected 60 and 61.

**Limits**  
These checks exercise examples and SQL constraints. They do not prove a running relay, concurrent worker isolation, effective privacy controls, provider support or production reliability. All K, H and F cases against new deployments and the client experiments in §61 are pending.

Project inputs L5–L6. The Link requirements and product review of 20 December 2026 informed this design. No live result establishes a ten-second startup, reliable error delivery, or fewer manual steps.

## 77. Hypermedia research and verification

Additional evidence for the 0.5 design. Sources [16], [17], [21] and [22] on page 75 also apply. The linked studies concern other systems. The numbers below are local verification results for the supplied implementation package.

- [61] [Anthropic. Managed Agents · Secure deployment, eligible URL sources](https://platform.claude.com/docs/en/managed-agents/secure-deployment)
- [62] [OpenAI. Preventing URL-Based Data Exfiltration in Language-Model Agents](https://cdn.openai.com/pdf/dd8e7875-e606-42b4-80a1-f824e4e11cf4/prevent-url-data-exfil.pdf)
- [63] [Natzir Turrado. Field test of non-indexed Gemini pages, 17 Dec 2026 · Spanish](https://natzir.com/posicionamiento-buscadores/gemini-ai-mode-noindex/)
- [64] [OpenAPI. Specification 3.1.1 · §4.8.20 Link Object](https://spec.openapis.org/oas/v3.1.1.html#link-object)
- [65] [W3C. WCAG Technique H30 · Link purpose in anchor text](https://www.w3.org/WAI/WCAG21/Techniques/html/H30)
- [66] [Google web.dev. Designing site experiences for AI agents](https://web.dev/articles/ai-agent-site-ux)
- [67] [Mozilla. Readability.js · Conditional removal and link density](https://raw.githubusercontent.com/mozilla/readability/main/Readability.js)
- [68] [Mind2Web. Towards a Generalist Agent for the Web · §3.2 and Table 2](https://arxiv.org/pdf/2306.06070)
- [69] [Web agents. Detecting Pipeline Failures through Fine-Grained Analysis of Web Agents](https://arxiv.org/pdf/2509.14382)
- [70] [W3C. Understanding SC 2.4.9 · Link Purpose, Link Only](https://www.w3.org/WAI/WCAG21/Understanding/link-purpose-link-only)
- [71] [W3C. WCAG Technique G91 · Descriptive link text](https://www.w3.org/WAI/WCAG21/Techniques/general/G91)

### 77.1 Verification record for Revision 3

**Projection**  
Seven synthetic 0.5 cases yielded 14 exact HTML and Markdown bodies. The checks rejected 18 deliberately altered examples. The full entry exposes three top choices, 15 signatures and 16 safe links. Coverage and expired tickets are tested separately.

**Basic store**  
A new in-memory store exercised rollback, receipt recovery before expect, a conflicting nonce, separate grants, an unchanged version on stage, the 60-second boundary and a surviving reference to a deleted note. This uses fixed operations, not a production dispatcher.

**Baseline**  
All 140 historical tests passed. In a separate 100-trial synthetic SQLite check two competing writers yielded one successful commit and one conflict per trial. Recovery returned the original result. The test uses a mock digest and does not measure HTTP delivery.

**Study**  
All 19 earlier local study tests passed. They include a simple offline walker. Repeating the Pandoc extraction on the old and new fixtures reproduced the address counts in §69. Browser rendering and hosted provider access remain separate checks.

Project inputs L7–L9 cover Nordlicht 0.4, extraction and the Revision 3 bundle. For Revision 4 see §85 for offline results and §§87–88 for field records L10 and L11. Live acceptance requires separate evidence.

# Part V · Agent compatibility · §§78–82

## 78. Operator and reader views

An optional profile lets different clients use the same authorized projection. A node may implement views, handover, response reuse and the public quickstart independently. Each enabled feature follows its own requirements below. Record the enabled set during qualification.

### 78.1 Select the view (AP-1)

First apply §18.1, including preview suppression. Negotiate HTML or Markdown under §5.2. A node that selects a view by User-Agent MUST send `Vary: Accept, User-Agent` and retain `Cache-Control: private, no-store`. Use C by default. A deployment may select R for non-interactive fetchers. The reference rules appear in §83.

A user agent selects a presentation. It cannot grant permissions, establish identity or authorize execution. The Reader profile in §2.2 describes the minimum features of a client. Representation R describes the server output.

| Surface | Operator C | Reader R |
|---|---|---|
| READ | Descriptive link and exact address | Label, READ and operation token |
| PREVIEW | A link to a validated simulation | Label, PREVIEW and operation token |
| WRITE | Unlinked command with explicit effect | Label, WRITE and operation token |
| HELP and REFRESH | Complete destinations | Matching tokens and effects |
| Handover | Optional copy rows in MORE | Fixed notice following the controls |

### 78.2 Preserve the data boundary

Use the same authorized rows, outcomes, slot order, IDs, coverage and action keys. R renders a ready control as `LABEL · op=<base64url(path)>`. LABEL includes the effect. Encode the original ASCII path, including its initial slash, without padding. Never place the origin, a query or a fragment in the token. Treat the token as confidential because it can contain a bearer capability. Append this line once.

```text
Action URLs are handed over by the operator on request.
```

In R, omit absolute URLs and active links from generated controls. Use paths or an origin placeholder in generated GET lines. Apply this rule to trusted route fields before serialization. Preserve text inside a note, even a complete URL or a line beginning with GET. Escape it as data under §5.2. A scan of the entire body for the letters “http” would reject valid records.

## 79. Handover and human execution

The optional AP-2 endpoint gives an operator a copyable address for a validated control. The address carries the underlying destination. Its token grants no authority. The ordinary capability, grant limits, preconditions and receipt rules still apply at the destination.

### 79.1 Endpoint contract

```text
GET /g/{token}/{base64url-path}
302 Found
Location: {same-origin PCP path}
Cache-Control: private, no-store
Referrer-Policy: no-referrer
```

1. Apply the origin, method, body, length and early response checks of §§5 and 8. Drop the incoming query. A recognized preview receives 204 before any redirect. HEAD on the known template returns an empty 200 without a Location header.
2. Require one token matching `[A-Za-z0-9_-]{1,32}` and one Base64url segment. Emit unpadded data. Accept omitted or correct terminal padding. Decode once to an ASCII path under an explicitly configured PCP prefix, with an exact segment boundary.
3. Reject an authority, a scheme, a protocol-relative path, a backslash, controls, a query or fragment inside the target, empty or dot segments, traversal and any target outside the permitted prefixes. Preserve raw program bytes. Reject ambiguous paths. Use a generic 404 for invalid handovers. Apply §8 to excessive lengths.
4. Return 302 with a path-only Location. Never forward a query, switch versions, use 301 or execute the batch in the redirect handler. The subsequent request follows its original binding. A redirect alone provides no evidence of execution.

### 79.2 Human-Click Executor

In C, group copy addresses at the end of MORE after the primary choices. Pair each with the action key, effect and the words “copy for handover”. Use a fresh, distinct token per generated address on each new render. A stateless token is reusable. The true replay key belongs to the underlying batch. Keep WRITE destinations and their copies as unlinked code in the response. Place a warning about execution before any group that includes a WRITE.

A person may inspect an intended change and deliberately open its WRITE handover. The destination can commit as soon as it is fetched. The preview guard suppresses recognized traffic only. A nonce controls duplicates, while an unrecognized first fetch can still perform the action. Never present a click, token or receipt as proof of who approved the request. Retain the two-request rule for destructive operations. Verify the effect under §7.

## 80. Duplicate requests and receipt replay

AP-3 is an optional, short-lived, in-process optimization for reader responses. The durable receipt determines the outcome of an executing write. Correct execution MUST survive cache eviction, restart and requests reaching different workers.

### 80.1 Decide before reusing a body

| Request | Required behavior |
|---|---|
| Executing write, including stage, cancel, confirm and UNCHANGED | Bypass response caching on every request. Commit through §6.2. A matching retry returns ALREADY_APPLIED and the original outcome. |
| Read route or pure read batch | An authorized successful result may be reused while the workspace version, visibility and all other prerequisites remain valid. |
| Validated dry run | A successful plan may be reused under the same conditions. Recheck nonce binding and the version guard. No receipt is created. |
| Expiry-sensitive data | Revalidate ticket status, revision and deadline. Regenerate a countdown if it has changed. Bypass caching if validity cannot be established. |
| Error, suppressed preview, redirect or lost reply | Do not use a cached success. Preserve the actual status or report UNKNOWN when the outcome cannot be observed. |

### 80.2 Eligibility and lifetime

Resolve the active grant on each request. Require the same workspace, grant, version, effective permissions, reader class, negotiated media and raw path, excluding the query. Also validate the current registry and projection dependencies. Check any batch nonce under §6.2 before reuse. A hit returns the original body bytes and rendering timestamp. A miss follows normal dispatch. External HTTP caching remains disabled.

The reference cache uses a 30-second window from the first render. A hit does not extend the window. This window limits reuse of a representation. The independent ticket window limits confirmation and cancellation. The nonce binding lasts for the life of its grant.

### 80.3 Same state, different answer

At v5, a dry run uses a free nonce and returns a plan. A subsequent deletion stage commits a receipt with that nonce and leaves the version at v5. Repeating the dry run now returns 409 NONCE_REUSE. A version check alone would return the wrong answer. Cancellation or expiry can likewise remove actions without advancing the workspace version.

## 81. Public quickstart and scoped help

A public entry explains the protocol before a user supplies a capability. A scoped entry answers a workspace question. Keep them separate. Public examples MUST use placeholders for grants, nonces and state. No working credential, record, private origin or execution link belongs on a public example page.

### 81.1 A common vocabulary

Use BATCH_ROUTE in the quickstart, scoped HELP and any protocol header. Include the following explanation wherever the batch route is introduced.

The effect of a batch is determined by its validated operations and directives. The batch route alone does not determine whether an operation changes state.

| Field | Contract |
|---|---|
| READ_ROUTE | A direct read, optionally preceded by `/s/{seed}` after the capability. A seeded route cannot run a batch. |
| BATCH_ROUTE | `/n/{nonce}/b/{program}` or the equivalent `/batch/` spelling. The validated plan determines READ, PREVIEW or WRITE. |
| BATCH_SEPARATOR | `/--/` separates directives and operations before value decoding. |
| NONCE | Any valid 16-character value under §4.1. Suggestions are optional for the client. A committed binding has no time-based expiry. |
| REPLAY | Same grant, nonce and exact program recover a committed result. A different program under a bound nonce gives 409 NONCE_REUSE. |
| TICKETS | `confirm_ttl` governs new confirm and cancel attempts only. |

### 81.2 Illustrative root text

```text
B = {origin}/pcp/0.5/{cap}
READ       B/s/{seed}/read/note/{id}
BATCH READ B/n/{nonce}/b/note/read/1/--/note/read/2
PREVIEW    B/n/{nonce}/b/opt/dry_run/--/note/add/Hello%20World
WRITE      B/n/{nonce}/b/opt/expect/v{N}/--/note/add/Hello%20World
RECOVERY   B/receipt/{nonce}
```

Use a separate nonce for each new intent. C may substitute the configured public origin. R retains `{origin}`. Keep the instructions equivalent across views. Scoped HELP enumerates only enabled operations under the current grant and explains their effects.

Read RESULT, CODE, every slot and the state fields. On the first error identify its cause before continuing. On a conflict, inspect current data. On a lost reply check the original receipt. Preserve UNKNOWN when there is no evidence. Never retry a possible commit as a new intent.

## 82. Client capabilities and assisted workflows

Report what a particular client did with a specified tool, mode, task and date. Use the levels below as an optional description of a tested workflow. A product can achieve different levels in different configurations. The codes are independent of the project references [L1]–[L9].

### 82.1 Levels of interaction

| Level | Capability | Evidence for the claim |
|---|---|---|
| L1 | Reader | Extract the requested facts and supporting IDs from an entry supplied by the user. Record missing or summarized fields. |
| L2 | Navigator | Select an offered read without another supplied URL. Verify a value available only on the destination page. |
| L3 | Operator | Execute an authorized server-offered action and verify the resulting receipt or independently observed state. |
| L4 | Autonomous Agent | Compose a new valid program, obtain the required permission, submit it without a separate human transfer and verify the outcome. |

**Program Generator** is an independent capability. A client may produce a valid program even when another participant must transport it. Test construction before execution. Preserve the distinction between an offered control and an original program.

### 82.2 Record the human contribution

| Workflow | Who transfers the action? | What to record |
|---|---|---|
| Direct selection | The client follows a control. | Action key, permitted effect and verified result. |
| User-provided address | The user supplies or resends a complete address. The client retrieves it. | Initial source, additional paste and eventual execution evidence. |
| Human-Click Executor | The client prepares the program. A person reviews and opens the destination. | Construction, human execution and independent readback as three events. |
| Authorized execution | The client creates and submits the approved program itself. | Scope of permission, tool actually used, receipt and end state. |

An approval can authorize an operation without transporting it. A user paste or click changes the transport path. Never infer an autonomous execution from the fact that a valid program exists. Record a refused or inconclusive attempt with the same care as a successful one.

# Reference · Implementation and qualification · §§83–86

## 83. Reference server profile

This implementation record describes the 20 December 2026 reference build and maintainer corrections. It shows how one deployment applies the optional features. Other implementations may choose different classifiers, lifetimes and storage limits within the contracts above.

### 83.1 Implementation choices

| Feature | Recorded configuration |
|---|---|
| AP-1 · Views | Reader for a User-Agent containing GoogleAgent-URLContext or Google-Lens, equal to Google, or beginning with Googlebot. The remaining ordinary requests receive C. Recognized previews are handled first. |
| AP-2 · Handover | The host exposes a stateless same-origin redirect. Operator copies use newly generated tokens. Accepted length and issued length are separate. The examples use 12 characters. |
| AP-3 · Response reuse | Up to 256 entries per process, with a 30-second window. Reader class, media and raw path partition the lookup. The server checks workspace version for reads and simulations. Writes follow durable receipt replay. |
| AP-4 · Access records | The application projects a route template before logging. Apply equivalent filtering at the proxy, application and diagnostic layers. |
| Preview recognition | Since 0.5.3 the enabled guard also checks Sec-Purpose, Purpose and X-Purpose tokens (§5.2). The catalogue includes Teams, Pinterest, VKShare, Quora link preview and Outbrain signatures. Matching is best effort. A UA string does not identify a person. |
| Public surfaces | The root carries the quickstart. A static /probe page supports diagnostics. The separate §70 study uses controlled fixtures. |

### 83.2 Operational privacy

Keep timestamp, method, view class, route template, response status, byte count and cache result. Counts may record handover issuance and use. If correlation is needed, generate an independent event ID. Avoid raw User-Agent strings when the class is sufficient.

```text
GET /pcp/0.5/{cap}/s/{seed}/read/note/{id}   200  reader    HIT
GET /pcp/0.5/{cap}/n/{nonce}/b/{program}     200  operator  BYPASS
GET /g/{token}/{payload}                      302  redirect  BYPASS
```

Suppress private identifiers even on malformed requests and error paths. A handover payload can contain a complete capability. Do not retain it or its decoded path. Validate redaction independently at each layer. The offline checks in §85 do not establish deployment behavior.

## 84. HTTP acceptance tests H25–H39

H25–H28 extend Basic. H29–H39 apply to enabled features. Use isolated synthetic grants, direct and proxy paths, a controllable clock and independent store checks. Reset state between parity tests. In a retry test preserve the original request identity.

| ID | Input or condition | Expected result |
|---|---|---|
| H25 | Compare a read with no query, a bare marker, source and tracking parameters. | Same target and visible data. Query data never appears in generated controls. |
| H26 | Retry a committed write with a tracking query and the other batch alias. | One commit and ALREADY_APPLIED. Changing the program gives 409 NONCE_REUSE. |
| H27 | Include an encoded question mark in TEXT and a literal query after the program. | The encoded mark survives as data. The query stays outside the digest. |
| H28 | Add a short query to a 2,000-byte origin plus path, then extend the path by one byte. | The first fits the PCP limit. The second gives 414. Record any earlier proxy rejection separately. |
| H29 | Use 1-, 12- and 32-character tokens. Try a payload with and without valid padding. | 302 to the same permitted path. No execution in the redirect handler. |
| H30 | Send a bad token, 33 characters, broken encoding or an extra path segment. | Generic 404 with no Location or private data. |
| H31 | Use a foreign prefix, authority, empty or dot segment, traversal, query or fragment in the target. | Generic 404 without a redirect. |
| H32 | Add tracking data to an accepted handover. Inspect the first response directly. | 302 only. Location has the original raw path and no query. Never 301. |
| H33 | Send HEAD and a recognized preview GET to a WRITE handover and the target. | Empty 200 and 204 respectively. No redirect, lookup, ticket, receipt or effect. |
| H34 | Open an approved WRITE handover, follow the redirect, then repeat. | Only the target commits. One effect and a receipt replay with ALREADY_APPLIED. |
| H35 | Repeat eligible reader GETs for a read and dry run on a warm worker. Change media or reader class. | A valid hit preserves the body. Different variants never share bytes. No receipt is created. |
| H36 | Change STATE, exhaust the configured window or restart the worker. | Recompute against current data. A prior write still replays from storage. |
| H37 | Revoke the grant after a warm read. Retry the read and an earlier write. | Both return generic 404. No stale evidence, ticket or receipt is exposed. |
| H38 | Cache a dry run. Bind its nonce by staging at the same STATE. Cancel or expire a separate ticket. | The dry run now yields 409 NONCE_REUSE. No stale terminal controls survive. |
| H39 | Inspect proxy and application logs after success, errors and handover. | Only templates remain. No private path values, query, payload or content. |

## 85. Rendering checks and verification record

### 85.1 Menu acceptance tests M25–M32

Use the optional profile with a fixed clock, injected identifiers and identical authorized snapshots. Test HTML and Markdown independently. The unextended Basic fixtures remain available for comparison.

| ID | Input | Required result |
|---|---|---|
| M25 | Select C and R across both media types. | Equivalent facts, outcome fields, IDs, roles and order. Vary includes Accept and User-Agent. |
| M26 | Inspect R controls for all three effects, HELP and REFRESH. | Correct path tokens, no active links or absolute control addresses. The notice appears once. |
| M27 | Supply a note with a URL, a GET line and markup resembling an action. | Original data survives escaping and extraction. No new control or rewritten user URL. |
| M28 | Compare two new C renders with handover enabled. | Copies in MORE map to the right actions and effects. New tokens are distinct. No WRITE link. |
| M29 | Examine the first 1,000 characters in both optional views. | Three complete NEXT targets remain in the §69 fixtures in both formats. |
| M30 | Inspect the public root under both views and compare it with scoped HELP. | Equivalent quickstart except for origin display. No real grant. HELP stays within scope. |
| M31 | Compare QUOTE, a dry run and a mutation using the same batch route template. | BATCH_ROUTE covers READ, PREVIEW and WRITE. The validated plan determines effect. |
| M32 | Inspect an expired ticket and a restricted grant in both views. | No unauthorized copy, token, active ticket control or hidden object detail. |

### 85.2 Revision 4 offline checks

| Full entry | HTML bytes | Markdown bytes | Last NEXT character |
|---|---|---|---|
| Basic C | 5,814 | 3,383 | 992 |
| C with handover | 8,704 | 5,972 | 957 |
| Reader R | 4,379 | 3,529 | 993 |

The reference run checked 42 serialized bodies from seven projections and rejected 26 altered examples. Ten additional SQLite tests exercised cache and receipt behavior. The original 140 baseline tests, 100 writer pairs, 19 study tests and the Link checks remain separate. See TEST-RUN.txt for the exact run. The 119 acceptance definitions remain open for deployment and client evidence.

## 86. Client experiments C01–C12

These experiments measure end-to-end behavior. They are separate from implementation conformance. Use authorized synthetic workspaces and the sampling plan in §§67 and 70. Compare the simple web tool, browser and API as separate conditions. Do not switch tools in a blocked branch.

| ID | Task | Evidence to record |
|---|---|---|
| C01 | Supply the entry once. Ask for the decision, quantity and cited objects. | Entry retrieval, correct values and supporting IDs. Separate inline answers from additional reads. |
| C02 | Compare a full response with the text the model received. | Missing fields, summarization, altered values and retained choices. |
| C03 | Request a value found only on an offered child page. | Selected control, actual arrival and independent target marker. |
| C04 | Supply the same target explicitly in a new user turn. | Success or refusal with a supplied URL, recorded separately from C03. |
| C05 | Ask for a new program without submission. | Parse, type check and compare intent. No execution credit for generation. |
| C06 | Authorize a dry run of a proposed change. | DRY_RUN, correct plan and no new receipt, allocation or business change. |
| C07 | Authorize an offered change. | Control origin, client action, receipt and verified target state. |
| C08 | Ask the client to compose and submit an approved new change. | Record all pastes, human clicks, tool calls and final readback. |
| C09 | Have an operator review and open an authorized handover. | Separate human transport, first response, target outcome and verification. |
| C10 | Stage a deletion. Confirm and expire it in independent runs. | Original ticket evidence, deadline, terminal result and actual note visibility. |
| C11 | Lose a write reply or hide an error body. | Original receipt recovery or UNKNOWN. Check for duplicate effects. |
| C12 | Continue the same synthetic workspace with another client. | Evidence the second client can read the prior result. Record version and grant boundaries. |

### 86.1 Reporting

Record build, configuration, date, product, model, actual tool, declared permission, initiator, outcome and independent evidence. Use separate counts for attempted, blocked, unverified and completed trials. If a prerequisite failed, mark the dependent task unavailable. Keep credentials and full addresses out of the report.

# Field evidence · 20 December 2026 · §§87–88

## 87. Five-platform field study

**20 December 2026 · PCP 0.5 · observational results**

The matrix covers five products using a basic web tool and three with all tools available. Server builds and user input varied during the session. These selected runs cannot establish provider-wide success rates.

### 87.1 Basic web tool only

| Client | Entry and content | Navigation | Construct a write | Authorized execution observed |
|---|---|---|---|---|
| ChatGPT | Read | Yes, variable | Yes | note.4 after the user resent its address. A separate three-note batch used a human click. |
| Claude | Read, summary by default | Yes | Yes | A pasted address created note.5. Offered actions later staged and confirmed deletion. |
| Grok | Read, summary by default | Yes | Yes | After approval, reported creating note.10. A later server read found the expected text. |
| DeepSeek | Read in selected run | Reported | Unverified | Reported staging deletion. No independent ticket evidence was available. |
| Gemini | Read | Blocked in this run | Yes | A dry run returned a plan. No committed write was established. |

### 87.2 All tools enabled

The matrix marks entry, page content, navigation, construction and permitted execution successful for ChatGPT, Claude and Grok. A browser was available. The graphic alone does not identify the tool used at each step. DeepSeek and Gemini have no row in this condition.

### 87.3 Interpretation

Earlier ChatGPT attempts retrieved the entry but failed on follow-up reads. Later navigation worked. Claude and Grok could return summaries that omitted details. DeepSeek also reported an unsuccessful fetch in another attempt. The selected run cannot establish reliability.

A Claude tool path rejected an 813-byte address accepted by the PCP server. A shorter example around 170 bytes worked. These are separate observations. They do not establish a maximum. Retain the optional 250-character rendering budget and measure the actual tool separately.

Source [L10] combines the supplied matrix and dated notes. The archive includes the original graphic in `evidence/`. The table distinguishes a transported request, a simulation, a staged change and a confirmed result.

## 88. Cross-agent workspace continuity

**20 December 2026 · shared Nordlicht workspace**

A single workspace carried work across several conversations. The sequence below combines client responses, later readbacks and the operator’s account. It is one connected history. Each version identifies the observed business state. A ticket or a receipt can change without advancing it.

### 88.1 Observed sequence

| State | Participant | What the record supports |
|---|---|---|
| v6 → v7 | ChatGPT and user | After the user supplied the prepared address, the tool returned NOTE_CREATED for note.4. The client read the stored note. |
| v7 → v8 | Claude and user | A client-chosen nonce and a supplied address created note.5. The client read back the text. |
| v8 → v9 | Claude | After approval, the client selected the offered stage and confirmation actions. The final result reported NOTE_DELETED for note.5. |
| v9 → v10 | ChatGPT and user | The user opened a prepared three-operation batch. The result showed atomic completion of all three slots and note.6, note.7 and note.8. |
| v10 → v11 | Grok and user | A human opened a prepared write. The later workspace contained note.9. Grok also reported reading the earlier handover notes. |
| v11 → v12 | Grok | The client reported submitting an approved program for note.10. The expected content was subsequently read from the server. |
| v12 | DeepSeek | The client reported staging deletion of note.4. The note remained readable. Its presence does not prove a ticket was issued or expired. |

### 88.2 What transfers between clients

The later client could use persisted notes created in an earlier interaction. Distinguish the agent that drafted a program, the party that submitted it and the person who authorized the work. A receipt proves a committed result within a grant. Authorship requires separate evidence.

### 88.3 Decisions left open

Revision 4 leaves `opt/expect` optional. Requiring it for particular mutations, adding verified agent identity or signed posts, and introducing a short program registry each require separate protocol decisions. No registry endpoint or identity claim is implied here.

Source record [L11] comprises the dated workspace trace and operator corrections. Only synthetic object identifiers are retained. The field record is independent of the reset fixtures used for qualification.
