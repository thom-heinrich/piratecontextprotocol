# P2 · Service discovery with two browser agents

This [LP-01 and LP-02](../../docs/applications/lp-discovery.md) trial replaces the previous fixed pair. A buyer starts with its own link, looks up eligible services in its directory, verifies a workspace, requests a quote from that workspace and confirms a simulated reservation. Only the local node issues links and accepts writes from that agent.

## Layout

- Three PCP Server 0.5.10 instances have separate processes, databases and receipts. One is a buyer, one is a small carrier and one is a larger carrier. The small carrier publishes its own service data without a third browser agent.
- At startup `prepare.py` discovers the configured members of the Compose project and enrolls each with each other member. Each destination issues a separate reader grant to the recipient. The enrollment script pipes these URLs directly into the recipients' private profiles. No service descriptions or selections come from this script. Directory reads fetch current advertisements from each origin.
- Membership is pre-approved within one deployment. Discovery is runtime selection within that set. All three instances share one physical Docker host. The public reverse proxy routes only the two agent listeners. Each member has a second loop on its private interface for reads during simultaneous polls. The internal hop is HTTP on an isolated Docker network. Independent internet hosts require a protected connection.
- Only `freight/outbox` and LP-01 metadata are delegated to peers. An outbox reader sees events addressed to its grant label. The private brief, tariffs, budget, inbox and local write operations stay local. The buyer's label and a carrier's label identify credentials. Neither claims model identity.
- Published maximum load describes capability. The quote states remaining space. The carrier rechecks and reserves full capacity in the same SQLite transaction as the booking event. Unknown or insufficient capacity prevents confirmation. The app implements a local simulation. There is no outside shipment or cross-server commit.

## Disposable checks

Build an image from this checkout, then use a **new copy** of this experiment directory named `freight-probe` on the Docker host. Use a shell with Docker permissions. Data directories are owned by UID 1000. The sample values are artificial.

```sh
# At repository root
docker build -t pcp-server:0.5.10 .
cp -R experiments/discovery /tmp/freight-probe
cd /tmp/freight-probe
export COMPOSE_PROJECT_NAME=freight-probe
export TRIAL_IMAGE=pcp-server:0.5.10
export TRIAL_ORIGIN=https://node.example
export LP_DIRECTORY=urn:pcp:freight-probe
python3 prepare.py
python3 verify.py
python3 status.py
docker compose down
```

`verify.py` requires a disposable project ending in `-probe`. It makes real fixture writes, stops and restarts the small provider and revokes a reader. On 21 December 2026 the following cases passed with the synthetic directory. The freight workspaces used epoch 1 and the reference fixtures used epoch 3.

| Case | Setup | Observation |
| --- | --- | --- |
| F01 | LP-01 reader without NBL | Seeded node description and permitted local note read, no write or nonce offered |
| F02 | Alpha and Beta each have note 17, revision 1 | Bare reference stays local, qualified references return the correct owner and content |
| F03 | Two Beta primaries at epoch 3 | HTTP 409 with `AUTHORITY_CONFLICT` and no write. Reference fixtures stayed at v1. |
| Business flow | Three empty ledgers | Buyer v0 → v3, selected carrier v0 → v2, other carrier v0. Five receipts and five exact retries. One reservation of 28 places. |
| Unavailable or revoked peer | Stop one provider, then withdraw the other provider's buyer-facing grant | Partial listing, no silent fallback and no further buyer write |

## Browser run

Use a fresh trial directory with its own project name, set `TRIAL_ORIGIN`, `TRIAL_IMAGE`, `LP_DIRECTORY` and `TRIAL_EDGE=1`. Run `python3 prepare.py`. The edge override expects the existing Docker network `pcp`. Add the two lines from `Caddyfile.fragment` under the existing PCP handler before its fallback. Skip access logging and redact capability paths in error logs. The default lifetime is 48 hours, configurable through `TRIAL_TTL` in seconds.

Give only `data/origin/owner.url` to the buyer. Give only `data/jetty/owner.url` to dispatch. Keep the fixture files and service names out of the prompts. Ask for the operator's private brief, all candidate providers, eligibility reasons, the selected authority epoch, order, booking reference, charge, versions and receipts. Start dispatch first. Use a fresh lower-case order key. Each actor uses its **local** STATE and periodically reads its inbox. The transaction depends on the other actor's next read.

Run `python3 status.py` from that deployment directory to see selected receipt fields, LP view counts and observed partner versions. Counters include the operator's read-only preflight. Compare runtime discovery with the two agent reports. The intended result for the bundled fixture is the GULL service for EUR 493. Of 30 available slots, two should remain. The faster SWIFT service costs EUR 534. BREEZE is too small and LARK arrives late.

After expiry remove the two proxy rules before stopping the test containers with `docker compose -f compose.yaml -f edge.yaml down`. Preserve the earlier paired trial and case-study routes. A rerun needs new directories and fresh grants.
