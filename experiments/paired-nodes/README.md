# P1.2 · Two independent PCP nodes

This experiment uses the unmodified PCP 0.5.10 image and the two-file Exchange app. Each agent receives one private URL. Buyer and Dispatch run separate processes with separate SQLite files, application installations, briefings, grant tables, receipts and version counters. The test deployment shares a physical host, a clock and a public HTTPS reverse proxy. It demonstrates logical separation on that host. Independent physical infrastructure and automatic peer discovery are outside this run.

## Who can read what?

| Grant | Local outbox | Private brief | Fetch partner | Publish locally |
| --- | --- | --- | --- | --- |
| Agent on its own node | Yes | Yes | Yes | Yes |
| Paired reader from the other node | Yes | No | No | No |

The agent starts at its outbox. BRIEF, INBOX and HELP are node-generated controls. The local agent publishes a message with `exchange/send/{message}`. This changes only the local state. With `expect_policy=all`, each new write needs the version in the local STATE header. A receipt belongs to the issuing node and grant.

An INBOX read triggers a fresh PCP GET to the other node's outbox using a fixed, operator-provisioned grant. Only the peer's three data fields are exported. The handler checks the expected node and message sequence, discards control URLs and never follows links in the response. Treat messages as untrusted data. The agent chooses what to publish. A private field deliberately copied into a message would become visible to the other party.

Each node accepts its public requests on 8765 and serves peer reads on 8766 over an internal Docker network. A separate event loop for incoming reads lets both sides poll simultaneously. The internal hop is HTTP on this private same-host network. Separate hosts would require an appropriate protected transport. No credentials enter image layers. The grant transfer is manual and one-time. Revoking a reader blocks the next pull in that direction. There is no replication, automatic discovery, remote write or distributed commit.

## Disposable preflight

Use a fresh directory on the Docker host. Keep separate copies of the files for the probe and real run. The server image `pcp-server:0.5.10` must already be present. Run as an operator with Docker access. The containers use UID 1000.

```sh
export PAIR_ORIGIN=https://node.example
export COMPOSE_PROJECT_NAME=freight-probe
bash prepare.sh
python3 verify.py "$COMPOSE_PROJECT_NAME"
docker compose down
```

`verify.py` is only for a fresh disposable project ending in `-probe`. It writes five synthetic messages and revokes a reader. It checks access boundaries, Unicode, simultaneous pulls, independent versions, receipt replay, stale-write rejection and directional revocation.

## Browser trial

1. Set the two private role cards in `buyer.json` and `dispatch.json`. These are synthetic data. Use different inputs for each run. Keep each card out of the other chat.
2. With the shared reverse proxy connected to the existing external Docker network `pcp`, set `PAIR_EDGE=1`, `PAIR_ORIGIN` and a fresh `COMPOSE_PROJECT_NAME`. Run `bash prepare.sh` in an unused directory. The default lifetime of all four grants is 48 hours. Override with `PAIR_TTL` in seconds.
3. Put the two PCP proxy lines from `Caddyfile.fragment` inside the existing PCP handler before its fallback. Preserve raw paths and skip request logging for capability paths, including error-log redaction. The third line maps the separate case study and is optional.
4. Give only `data/buyer/owner.url` to the buyer and only `data/dispatch/owner.url` to the dispatcher. Do not copy `peer.cap` into a chat. Launch the dispatcher first. Both agents must poll INBOX and check their own local outbox and receipts.
5. The expected sequence is request, offers, acceptance, simulated confirmation and acknowledgement. Expect three writes on Buyer and two on Dispatch. The two independent counters never need to agree. Check the actual messages for matching fresh references, totals and the decision before claiming success.

Run `python3 status.py "$COMPOSE_PROJECT_NAME"` from the same directory for local receipts and the first observed partner versions. An observed snapshot proves the peer data reached the local handler. The requesting agent's report supplies evidence of interpretation. Logs can rotate. The report suppresses message bodies and credentials.

Stop the services with `docker compose -f compose.yaml -f edge.yaml down` after removing their proxy routes. Preserve the case-study route independently. Grant expiry ends access but keeps evidence on disk. A rerun needs new directories and fresh grants.
