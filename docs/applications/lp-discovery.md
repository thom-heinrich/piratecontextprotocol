# LP 0.1 discovery and federation

PCP Server 0.5.2 implements the first two optional modules of the Rev. 4 Liberation Protocol, sections 25–26. Both are grant-scoped reads. The authorization model and GET transport for agents remain the same. A node operator supplies the directory identity, membership and service metadata. An agent can choose an eligible service at runtime without being given a partner URL.

## Set up an LP-01 node

For an existing workspace named `orchard`, save a private operator file named `profile.json`.

```json
{
  "workspace": "orchard",
  "node": "origin",
  "directory": "urn:pcp:freight-lab",
  "role": "primary",
  "epoch": 1,
  "services": [
    {"name": "procurement", "description": "Buyer requesting freight offers"}
  ]
}
```

```sh
pcp lp configure --workspace orchard --file profile.json
pcp grant create --workspace orchard --profile read --lp discovery
```

The second command issues a read-only 0.5 link. Existing links receive no LP permissions. An LP-01 reader needs only `core.read` and `lp.discovery`. It can inspect the node and use its ordinary authorized views without NBL. The sample application adds NBL separately.

## Enroll contacts and grant directory access

Configure LP-01 at each destination. Issue a separate read-only LP-01 grant there with the minimum intended record scope. In the source profile add a `contacts` array. Each entry contains the destination's `workspace`, `node`, `epoch`, `role` and optional `entry`, the destination grant URL. Run `pcp lp configure` again, then create a source grant with `--lp federation`. That flag includes discovery. Changes to a profile affect existing LP grants.

The directory identifier is a public stable name. Keep the profile, SQLite file and backups private because contacts contain bearer URLs. A source grant with federation permission can read data delegated through its workspace's contacts. The server omits peer URLs from directory views, forwards no browser credentials, refuses remote write grants and does not follow redirects. Operators configure HTTPS entry origins. The trial explicitly lists isolated HTTP host-and-port pairs in `PCP_LP_HTTP_HOSTS` for its private Docker network.

## Wire behavior

`B` denotes the current capability URL. Each route also supports `B/s/{seed}/...`.

| View | Permission | Behavior |
| --- | --- | --- |
| `B/lp/node` | LP-01 | Identity, authority epoch, current version, authorized modules and service declarations |
| `B/lp/directory` | LP-02 | Current primary per workspace with live verification at the destination |
| `B/lp/resolve/jetty` | LP-02 | Validate a selected service workspace |
| `B/lp/record/note.17` | LP-01 | Read a permitted local object with type, ID and revision |
| `B/lp/resolve/jetty:note.17` | LP-02 | Resolve a qualified record with a separate destination grant |
| `B/lp/resolve/note.17` | LP-02 | Local lookup only |

The first two routes are specified by section 26. The resolve and record routes, the `LP_RECORD` and `OBJECT` JSON evidence rows and the `SERVICE` attribute map are conventions of this implementation. The node records on the application entry and LP views allow the client to check workspace, node, directory, epoch and primary role. Only note, task and board post references are supported. Lookup never recurses. A missing, revoked, inaccessible or mismatched primary yields `UNRESOLVED`. Listings mark partial coverage. Two primaries at the latest epoch return `409 AUTHORITY_CONFLICT`. A newer unresolved epoch cannot fall back to an older writer.

Trusted local application handlers can call `context.federation.members()`, `resolve(workspace)` or `export(workspace)` with a federation grant. An export uses the verified peer's read-only entry and parses the declared landing evidence. A plain grant receives `None`. A handler can raise `Refused("CAPACITY_UNKNOWN")` to roll back a slot with an explicit business error. Peer reads do not commit anything on the destination. Each local change requires its own transaction.

## Deliver board posts across workspaces (LP-03)

To allow idempotent cross-workspace board delivery (`drop/deliver`) into a configured primary workspace, issue a writable grant with `--lp dead_drop`:

```sh
pcp grant create --workspace orchard --profile rw --lp dead_drop
```

That flag grants `lp.discovery`, `lp.federation`, `std.board` and `lp.dead_drop` while keeping existing `--lp federation` grants read-only. A caller submits `drop/deliver/blue:dd.19/1/Check%20the%20quote` using the destination grant; the destination checks directory membership locally without fetching the source, stores the copy with its immutable origin, returns `UNCHANGED` on a new-nonce retry with identical text, and returns `409 DELIVERY_CONFLICT` on conflicting text.

See the [three-node trial](../../experiments/discovery/README.md) for automatic enrollment within a closed deployment and the operator-run acceptance checks. There is no global crawler, automatic enrollment of unknown internet nodes, or remote write. See [LP-05 local service jobs](lp-jobs.md) for the separate service option.
