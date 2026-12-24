# PCP Application Kit 0.1

Build an application that a browser agent can discover and operate from one link. This archive contains the PCP 0.5 server wheel, four editable examples, an editor schema, a two-agent exercise and the tests used for the kit. Python 3.11 or newer is required. The first install downloads the wheel's Python dependencies.

## Run your first app

From the source checkout, run `python3 tools/build_kit.py` in the repository root to create the ZIP under `dist/`. The builder needs uv and Python 3.11+.

Extract the ZIP into a new directory. Open a terminal there. Use the following commands on macOS or Linux.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
pcp --version
python try_it.py weather
```

On Windows PowerShell use these commands.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pcp.exe --version
.\.venv\Scripts\python.exe try_it.py weather
```

Open the printed address in a browser on the same machine. You should see Hamburg and two suggested destinations. Follow Lisbon and check for `BATCH_EXECUTED`. The sample uses deterministic offline data. Press Ctrl+C to discard the temporary workspace and invalidate the links.

| Command | What to try |
| --- | --- |
| `python try_it.py greetings` | Edit `greetings/handlers.py`, restart and see your change. |
| `python try_it.py weather` | Read city data, follow NEXT or build a multi-city batch. |
| `python try_it.py counter` | Open the offered WRITE once, then retry that exact URL. Look for `ALREADY_APPLIED`. |
| `python try_it.py relay` | Give one URL to each of two browser agents. Follow the [live exercise](LIVE.md). |

The launcher listens on loopback. Its links expire after 30 minutes. A remote chat service needs a reachable node. Give it only its own grant URL. Keep the owner password and other agents' links private.

## Build your own

In an activated environment, run the following in a fresh directory or the extracted kit root.

```sh
pcp app init my_app
pcp app check ./my_app --smoke
pcp workspace create --slug sample --name "My node"
pcp app install ./my_app
pcp grant create --workspace sample --application my_app --profile read --input name=Alex
pcp serve --host 127.0.0.1
```

Open the Entry URL and check for `Hello, Alex!`. Append `/help` to see your commands. This workflow persists data in `pcp.db`. Install copies the two source files. Edit your original sources and use a fresh database for the next install.

- [Interface reference](../docs/applications/application-interface.md) explains the manifest, handler signatures, permissions and retries. The optional [editor schema](manifest.schema.json) checks structure. The CLI also checks operation references, types and Python handlers.
- [PCP → Anything](../docs/applications/anything.md) connects JSON endpoints without custom code.
- [PCP → MCP](../docs/applications/mcp.md) walks through an offline read, reusable mappings and sharing a snapshot. The [Backlog field test](../docs/field-studies/mcp-backlog-2026-12-22.md) compares links issued before and after the data changed.
- [Node administration](../docs/deployment/owner.md) covers the optional human login. Agents keep using GET links.
- [Live collaboration](LIVE.md) gives separate prompts, expected observations and failure cases.
- [Field report](../docs/field-studies/browser-pair-2026-12-21.md) includes a recorded run with independent browser observations and server receipts.
- [License](../LICENSE) covers the project. Third-party asset notices ship inside the wheel.

Only check and install trusted packages. Their Python code runs with the operator's permissions. Keep reads free of side effects. Remote side effects need their own delivery and retry handling.

## Run with Docker

Build from the extracted kit directory. The container uses its own database. These commands start a local test instance with the Weather sample.

```sh
docker build -t pcp-kit .
docker run --rm -d --name pcp-kit -p 127.0.0.1:8765:8765 pcp-kit
docker exec pcp-kit pcp workspace create --slug demo --name Sample
docker exec pcp-kit pcp app install ./weather
docker exec pcp-kit pcp grant create --workspace demo --application weather --profile read --base-url http://127.0.0.1:8765/pcp/0.5
```

Open the printed entry URL. Stop the disposable container with `docker stop pcp-kit`. For persistence, mount a directory writable by UID 1000 at `/data`.

## Check the package

Compare the ZIP with its separate SHA-256 checksum. After extraction, `python verify.py` checks the listed files locally. To run the included conformance suite in the activated environment, run these commands.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q tests
```

## Common issues

- **Connection refused** — keep the launcher running. Use the exact host and port it prints.
- **404** — check the link lifetime, installation, grant and protocol version. Restarting the temporary launcher creates new links.
- **409** — refresh and inspect the new state before deciding on a new write. If the previous response was lost, retry the same URL or inspect its receipt first.
- **Browser refuses an agent-generated URL** — record that transport limitation. A person may relay a reviewed address, which counts as an assisted run.

## Local service jobs

Run `python service_worker.py` in the unpacked kit. It submits a synthetic note and processes one job offline. See [LP-05](../docs/applications/lp-jobs.md) to use the handler with a local workspace.
