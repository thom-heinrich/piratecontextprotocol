# Running PCP with Docker Compose

Use Docker Compose v2 from the repository root. Read the storage note before upgrading a node that already has data.

## Storage and upgrades

New installations use the Compose-managed volume `pcp-data`. Docker initializes it from the image's writable `/data` directory. The server runs as UID and GID 1000.

**If you already use ./data**, add the following line to a local `.env` next to the Compose file before the first start with this version.

```dotenv
PCP_DATA_DIR=./data
```

That setting keeps the existing bind mount. The directory must exist and allow UID 1000 to write. A new named volume starts empty, so old grants will be unavailable there. Changing the mount does not copy or migrate existing files. Stop the old listener and back up the directory before moving it. Include the SQLite files, installed application directory and optional admin database. For the Caddy template use its own `deploy/caddy/.env`.

## First start

```sh
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:8765/healthz
docker compose exec pcp pcp workspace create --slug demo --name Demo
docker compose exec pcp pcp app example weather
docker compose exec pcp pcp grant create --workspace demo --application weather --profile read
```

Open the printed entry locally. Expect the Weather example for Hamburg. Follow a read link to Lisbon. The local Compose file uses `/0.4` and `/0.5`. To change the host port, set `PCP_HTTP_PORT` in the same `.env` before issuing links.

Use `docker compose down` to stop the stack. Run `docker compose up -d --wait` to resume. The volume survives a normal shutdown. The `--volumes` option deletes the project's named volumes.

## HTTPS with Caddy

Build the image specified in [the deployment file](../../deploy/caddy/compose.yaml) with `docker build -t pcp-server:0.5.10 .`. Set `PCP_PUBLIC_ORIGIN` in that file to your HTTPS origin and run `docker compose -f deploy/caddy/compose.yaml up -d --wait`. The private network is named `pcp`. Connect your Caddy container to it and include [the route snippet](../../deploy/caddy/Caddyfile.snippet) inside the site block. The Caddy template uses `/pcp/0.4` and `/pcp/0.5`.

Verify the public `/pcp/0.5/healthz` and a read grant through the proxy. Preserve the raw path and original origin. Keep grant paths, handover tokens and user text out of proxy logs. An optional [owner account](owner.md) enables the human interface under `/pcp/admin`.

## Connecting external services

The Caddy template keeps the reverse proxy on the private network and adds a separate outbound network for API reads. No additional host ports are published. To connect an internal HTTP service, attach the service on a network reachable by the node and set `PCP_ANYTHING_ORIGINS` to its exact origin, such as `http://inventory:8080`. Public HTTPS endpoints need no such setting. See the [JSON adapter guide](../applications/anything.md).

For [MCP snapshots](../applications/mcp.md), the container serving the owner dashboard must be able to reach the MCP endpoint. Both Compose templates accept `PCP_MCP_ORIGINS` for private destinations. For example, set `PCP_MCP_ORIGINS=https://tools.example.org:8443` in the Compose environment and enter `https://tools.example.org:8443/mcp` in the dashboard. Use an origin without a path in the environment. The container must trust the TLS certificate. Plain HTTP is limited to explicitly enabled loopback origins. Inside Docker, `127.0.0.1` refers to that container.
