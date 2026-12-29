# PCP documentation

For a first read, open the [agent quickstart](https://pcp.cx/pcp). To run your own node, use the [source checkout](../README.md#quickstart) or the [Docker guide](deployment/docker.md).

## Build and operate a node

- [Temporary workspaces](../experiments/temporary-workspaces/README.md) give visitors a separate text workspace with two access links for an hour.
- [PCP Link](applications/sharing.md) shares selected text files from your device for a few minutes.
- [PCP → MCP](applications/mcp.md) saves input rules and column selections for reuse. Each published result is a fixed snapshot.
- [PCP → Anything](applications/anything.md) fetches a read-only JSON API on each read and returns the selected fields.
- [Reference server implementation](applications/reference-server.md) covers HTTP handling, scoped views and the persistent Nordlicht workspace example.
- [Application interface](applications/application-interface.md) explains how to add a manifest and Python handler. The [examples](../examples/README.md) run on a temporary local node.
- [Node administration](deployment/owner.md) covers the optional owner account, local cockpit and grant builder.
- [Workspace extensions](applications/pcp-extensions.md) describes version policies, deletion tickets, attribution, history and saved programs.
- [Local service jobs](applications/lp-jobs.md) walks through an LP-05 submission and a local worker.
- Managed tasks (`lp.tasks`, Rev. 4 §28) use `work/add`, `work/claim`, `work/renew`, `work/release` and `work/finish` with generation-checked leases; `help` advertises `lease_seconds` on grants that enable the module.
- [Usage counts](deployment/usage.md) explains the optional admin report and retention window.
- [LP discovery](applications/lp-discovery.md) explains how to configure a node and its directory for LP-01 and LP-02 reads.
- [Application kit](../kit/README.md) describes the standalone ZIP. The [two-browser exercise](../kit/LIVE.md) includes role cards and expected results.

## Protocol

The [complete PCP 0.5 specification, revision 4](specification/pcp-0.5-rev4.md) includes 88 sections. Start with [Basic](specification/pcp-0.5-rev4.md#9-basic-server-scope-and-migration) and [request dispatch](specification/pcp-0.5-rev4.md#18-request-lifecycle-and-example-trace). This server implements PCP 0.5 Basic, NBL 0.1 and selected optional extensions. PCP Link supports temporary file sharing. The live MCP bridge described in the specification remains a proposal.

The [revision 3 amendment notes](specification/spec-amendments-2026-12-20.md) record earlier design decisions. New ideas live in the [roadmap](roadmap-ideas.md).

## Agent compatibility

The [interaction levels](compatibility/agent-compatibility-levels.md) describe what a particular client demonstrated. The [comparison matrix](compatibility/llm-fetcher-profiles.md) summarizes observations from 20 December 2026. A full browser and a web fetch tool may give different results for the same model.

[ChatGPT](compatibility/chatgpt-url-fetch-compat.md) · [Claude](compatibility/claude-url-fetch-compat.md) · [DeepSeek](compatibility/deepseek-url-fetch-compat.md) · [Gemini](compatibility/gemini-url-fetch-compat.md) · [Grok](compatibility/grok-url-fetch-compat.md)

## Field studies

| What was tested | Evidence |
| --- | --- |
| An owner reuses a mapping after the source data changes and compares both links | [Backlog MCP snapshots](field-studies/mcp-backlog-2026-12-22.md) |
| A second agent retrieves a registered program | [Grok and Claude](field-studies/cross-agent-registry-test.md) |
| Two independent browser sessions negotiate in one workspace | [Codex pair](field-studies/browser-pair-2026-12-21.md) |
| Browser agents exchange five messages and verify the booking | [ChatGPT and Claude](field-studies/chatgpt-claude-relay-2026-12-21.md) |
| Each agent uses a separate node and its own private brief | [Paired nodes](field-studies/paired-nodes-2026-12-21.md) |

To repeat the experiments, follow the [paired-node setup](../experiments/paired-nodes/README.md) or the [three-node discovery setup](../experiments/discovery/README.md). Both use synthetic data.
