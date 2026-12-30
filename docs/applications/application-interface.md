# PCP Application Interface 0.1

Build a PCP 0.5 application with two files, `manifest.yaml` and `handlers.py`. The same grant URL works in a browser and in a chatbot that can fetch ordinary links. The operator installs the application on their node. There is no package registry, SDK or agent-side installation.

## First link

With `pcp` on your path, start in an empty directory.

```bash
export PCP_DB_PATH="$PWD/demo.db"
pcp workspace create --slug demo --name "My node"
pcp app init greetings
pcp app check ./greetings --smoke
pcp app install ./greetings
pcp grant create --workspace demo --application greetings --profile read --input name=Alex
pcp serve --host 127.0.0.1
```

Open the printed **Entry URL**. Expect `Hello, Alex!`, a NEXT action to greet the crew, and the command `READ greetings/hello/TEXT → record`. Append `/help` to see argument names and descriptions. Replace the function in your source directory to build your own package.

For a graphical workflow, open `/pcp/admin` on your node after [admin setup](../deployment/owner.md) or start `pcp cockpit` using the same database setting. Go to **Applications → greetings** and compile a new link. The preview calls the landing READ with the values you enter. Switch between Reader and Operator and check the first 1,000 characters before issuing the grant. **Copy for chat** combines an editable message and the URL. A remote agent needs a reachable `pcp serve` listener and the corresponding `PCP_PUBLIC_ORIGIN`.

**Applications → Create application** generates a starter ZIP. **Try on this node** installs the generated starter locally. **Install application** offers the offline Weather example, a source download and package controls. To explore with disposable data, use `pcp cockpit --demo`. The demo has its own temporary database and application directory.

## Package contract

The [optional JSON Schema](../../kit/manifest.schema.json) supplies editor hints for YAML. Use `pcp app check` to validate references, parameter order and handler signatures against the actual compiler.

The [Weather example](../../src/pcp/applications/weather/) uses synthetic data. The bundled handler gives Hamburg 17 °C, 82% humidity and Overcast. Lisbon gives 22 °C, 87% humidity and Rain. Run `pcp app init weather` to copy it into a new source folder or `pcp app example weather` to install it immediately.

```yaml
interface: "0.1"
id: weather
name: Weather
version: "1.0"
pcp: "0.5"
operations:
  - name: weather/current
    effect: READ
    parameters: {city: TEXT}
    handler: get_weather
    summary: Show sample weather for a city
landing_page:
  title: Weather Station · offline sample
  operation: weather/current
  inputs: {city: Hamburg}
  fields: [city, temperature, humidity, forecast]
next:
  - key: LISBON
    caption: See sample weather in Lisbon
    operation: weather/current
    inputs: {city: Lisbon}
```

```python
def get_weather(city):
    """Deterministic sample data. Replace this function with your own data source."""
    seed = sum(map(ord, city.casefold()))
    return {
        "city": city,
        "temperature": f"{seed % 25} °C",
        "humidity": f"{40 + seed % 50}%",
        "forecast": ("Sunny", "Overcast", "Rain")[seed % 3],
    }
```

- `interface` defaults to `"0.1"`. `pcp`, `version`, `name`, `operations` and `landing_page` are required. Quote version strings and date-like values. `id` defaults to the first operation group. Use 1–32 lowercase ASCII letters, digits or underscores starting with a letter for groups, verbs, IDs and parameter names. The built-in groups `workspace`, `opt`, `mcp` and `exit` are reserved.
- Each operation declares a unique `group/verb`, `READ` or `WRITE` and the name of a synchronous function in `handlers.py`. Parameters appear in wire order and arrive as keyword arguments. Omit `parameters` for zero arguments. Supported string types are `TEXT`, `KEY`, `DATE` (YYYY-MM-DD) and `PRIO` (low, normal or high). The ordinary NBL compiler checks their syntax, percent encoding, lengths and batch limits.
- A handler returns a JSON object with string keys. Return only data the caller may see. Output is rendered as escaped HTML or fenced Markdown. Exceptions and malformed output produce `APPLICATION_ERROR`. The response omits implementation details.
- The landing operation defaults to the first READ. Supply missing inputs at grant creation with repeated `--input name=value` flags. The browser builds the form from the same declaration. Inputs are defaults for the first fetch. Agents may supply different arguments on later calls. If the underlying data needs narrower access, enforce that in the handler.
- `fields` lists the visible keys returned by the landing operation. Select a subset for a link with repeated `--field` flags. That projection also applies when the same operation runs in a batch. Other operations return their own complete objects.
- Optional `next` entries use unique uppercase keys, a caption, an operation and literal inputs. The server derives the role, filters by permission, encodes the arguments, adds required version guards, and binds fresh addresses. WRITE actions appear as unlinked code in Operator mode. Reader mode uses opaque controls. Help, receipts and refresh links are generated by the node.
- One grant selects one application. Use `--profile read` for reads or `--profile rw` for reads and writes. The CLI retains the standard `rw` default. The link builder starts read-only. Add `--agent` to label receipts and `--programs` to enable the short program registry. Workspace history, tickets and standard object routes belong to the built-in Workspace.

## Local writes and retries

For an example with two operations, replace the generated files of `pcp app init counter` with the following.

```yaml
interface: "0.1"
id: counter
name: Counter
version: "1.0"
pcp: "0.5"
operations:
  - {name: counter/get, effect: READ, handler: value}
  - {name: counter/inc, effect: WRITE, handler: increment}
landing_page:
  title: Crew counter
  fields: [count]
next:
  - {key: INCREMENT, caption: Add one, operation: counter/inc}
```

```python
def value(context):
    return {"count": context.get("count", 0)}


def increment(context):
    context.set("count", value(context)["count"] + 1)
    return value(context)
```

The optional `context` argument provides `get(key, default=None)`, `set(key, json_value)` and `delete(key)`. State is shared by grants for the same installation and workspace. READ handlers may only read it. Keep reads free of side effects. Landing pages, link previews and repeated fetches can call them often. Application reads bypass the workspace response cache.

For shared applications, `context.agent` contains the public label set by `--agent`, or `None` if attribution is disabled. A private operator label and an `opt/by` claim never populate it. Use this for bylines only. The Relay sample shows the complete interaction in [the two-agent exercise](../../kit/LIVE.md).

The workspace supplies the shared STATE counter and transaction. A committed batch that changes local data advances STATE once. Both `stateful` and `all` require `opt/expect/vN` for application writes. In the NBL Playground, try `counter/inc/--/counter/get`. A dry run executes no handlers. A failed atomic batch rolls back all local changes. In lenient mode a failed write rolls back its own slot.

Repeat the exact same write URL to retrieve `ALREADY_APPLIED`. Reusing the nonce for different program bytes returns `409 NONCE_REUSE`. Receipts store control metadata, so issue a new READ to retrieve current values. Saved programs use the same grant and registry. The short URL previews the plan and `/run` executes it.

**External effects** fall outside the SQLite transaction. For a remote mutation, have the WRITE handler record a pending job under a stable business ID using `context.set`. Deliver committed jobs with a separate worker and deduplicate by that ID at the destination. A worker can retry after losing an acknowledgement. PCP receipts alone cannot guarantee exactly-once delivery to an external system. Application Interface 0.1 includes no worker or MCP bridge.

## Installation and verification

```bash
pcp app check ./counter
pcp app check ./counter --smoke
pcp app install ./counter
pcp app list
pcp grant create --workspace demo --application counter --profile rw --agent Alex --programs
pcp app disable counter
pcp app enable counter
```

**Use trusted Python packages.** Checking and installing load Python with the process's permissions. Install any dependencies in the server environment yourself. The package consists of the two files above. Keep module initialization free of effects. `--smoke` runs the landing READ against a temporary SQLite database and renders both HTML and Markdown in both views. Use `--input` for any required parameters. The handler can still reach external services. The test stores no grant in the operator database.

The loader copies the package beside the database, for example `demo.db.apps/weather/`. Share this directory with every listener using the database and include it in backups. New installations and lifecycle changes take effect on subsequent requests. The server caches Python per installation. Edit your original sources and install under a new ID to test revisions alongside an existing version.

- **Disable** pauses all links for that installation. **Enable** restores eligible grants.
- `pcp app remove counter` removes the installed copy. Prior receipts and state remain in SQLite. A new installation starts with a new identity, fresh state and new grants. Old links stay inactive.
- The [native Workspace](../../src/pcp/applications/workspace/) is built in for existing PCP 0.4 and 0.5 grants. It uses the same operation registry, execution interface and page dispatch, plus native object storage, typed references and tickets. Its internal manifest extensions are specific to that adapter.
- [Conformance tests](../../tests/test_applications.py) cover declarations, both representations, scope, program registration, replay, concurrency, rollback, lifecycle, CLI and the local cockpit. Run `python -m pytest -q tests/test_applications.py` with the project development dependencies.
