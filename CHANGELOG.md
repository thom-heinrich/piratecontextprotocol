# Changelog

## 0.5.10

- Start a [temporary workspace](https://pcp.cx/#demo) empty or with sample data. Copy a prompt for your chat and distinguish a link open from a saved reply.
- Enable [LP-05 local jobs](docs/applications/lp-jobs.md) with `pcp grant create --lp services`. Try the offline worker in the source or application kit. The server records acceptance before the worker runs and keeps uncertain outcomes for review.
- Operators can enable [private usage totals](docs/deployment/usage.md) for up to 30 days. The feature is off by default.
- Include the community walkthrough for verifying a first write, additional federation tests and the local job implementation from PRs #6, #7 and #8. PCP stays at 0.5 and NBL at 0.1.

## 0.5.9

- Credit [Thom Heinrich](https://thomheinrich.com/) as the creator and maintainer of Pirate Context Protocol in the documentation, MIT license and Python package metadata. The existing PCP Contributors notice remains in place.
- The [Revision 4 PDF](https://pcp.cx/try/PCP-0.5-Technical-Specification-Rev4-Thom-Heinrich.pdf) now names the author on the first page and in the document properties. The protocol, attached files and server behavior are unchanged from 0.5.8.

## 0.5.8

- [Start a temporary workspace](https://pcp.cx/#demo) with separate read-only and read/write links. Each workspace holds text in memory for up to 60 minutes. Deleting it ends both links.
- Hosts can enable abuse reports for temporary workspaces and file shares. A neutral ID identifies the share. The operator can review the report and block that share in **Admin → Reports**. Reporters get a private status link.
- The [self-hosting guide](experiments/temporary-workspaces/README.md) covers the optional services. Existing installations keep their configuration. PCP remains at 0.5 and NBL at 0.1.

## 0.5.7

- Build forms from nested MCP schemas with lists, choices, dates, decimal values and JSON inputs.
- Save input rules and result paths for a later owner-approved read. Select a whole column with `[*]` and keep missing values aligned.
- Try the Library and Sensors examples offline. Agent links continue to read fixed snapshots.

## 0.5.6

- Discover tools from a Streamable HTTP MCP server in **Applications → PCP → MCP**. Review a read, run it once and choose which result fields to share.
- Create a temporary link or save a read-only application for the link builder. Agent requests read the snapshot without calling MCP.
- Filter result fields, select whole groups and switch tools without reconnecting. The editor supports multiple-choice filters and text or numeric IDs.
- Try the offline inventory example and see the dashboard in the README.

## 0.5.5

- Share a reviewed, read-only snapshot of selected text files through PCP Link in the browser or with `pcp link share`. Run the optional relay with `pcp link relay`.
- Open the dashboard’s **(?)** explanations by mouse, keyboard or touch.

## 0.5.4

First GitHub release of **PCP Reference Server & Application Host**.

- Connect an existing read-only JSON API in **Applications → PCP → Anything**. Inspect the response, select fields and issue a scoped agent link without writing code.
- Bundle the application kit with a verified server wheel, sample applications and tests.
- Include the updated README, architecture diagrams and deployment guides in the Python source distribution.
- Keep PCP 0.5 Basic, NBL 0.1 and the PCP 0.4 compatibility routes. Existing grants and SQLite workspaces need no manual conversion.

## 0.5.3

- With the preview guard enabled, prefetch, prerender and preview GETs identified by purpose headers return 204 before lookup, execution or handover.
- Keep the Nordlicht quote and eligible presets available across page boundaries. Grant scope, explicit selections and deletion still apply.
- Mark continuation lines inside Basic evidence with `│ ` so multiline content cannot introduce records. Put handover copies after MORE.
- Document the reference choices for deletion stages, invalid input and dry runs. The [online specification](https://pcp.cx/try/spec.md) includes the clarifications. The [original test ZIP](https://pcp.cx/try/PCP-0.5-Implementation-Rev4.zip) retains the original response fixtures.

## 0.5.2

This source release includes the PCP 0.5 Basic reference server with PCP 0.4 compatibility and NBL 0.1. The wire protocol remains at 0.5.

### Server and applications

- Configure optional LP-01 and LP-02 reads for node identity, directory discovery and scoped references.
- Install trusted application handlers with the application interface. The demo Workspace remains built in.
- Build a scoped link with its own first page, inspect receipts and revoke grants from the owner interface.
- Try synthetic room and freight examples, including two independent PCP instances and a directory with three nodes.

### Packaging and tests

- Include the revision 4 specification and the reference fixtures for 90 parser cases and seven pairs of rendered responses.
- Keep the owner guide independent of the repository homepage. Verify the downloadable kit with an installed wheel.
- Check Python 3.11–3.13, the package contents and a Docker first start in CI.
- Distinguish a URL from a nonce that happens to contain the letters `http` in the reader tests.

### Storage change for Compose users

The local and Caddy templates use a named volume by default. **Existing deployments using ./data should set `PCP_DATA_DIR=./data` before starting the new templates.** Read the [storage guide](docs/deployment/docker.md#storage-and-upgrades) first. Existing bind mounts are not migrated automatically.
