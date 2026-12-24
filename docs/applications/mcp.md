# Share an MCP tool result with a web agent

Run `pcp cockpit` and open **Applications → PCP → MCP** in the [owner dashboard](../deployment/owner.md). The PCP node connects to the MCP service. Choose the regular cockpit for this workflow. The disposable Demo Workspace keeps external connectors disabled.

**A mapping remembers what to ask for. A snapshot holds the answer from one run.** You decide when to run the tool again. Each link continues to serve the result you chose to share.

| Action | What happens |
| --- | --- |
| **Discover tools** | Lists the tools and builds input forms without invoking a tool. |
| **Run once** | Checks the selected tool again and invokes it once with the reviewed inputs. |
| **Save mapping** | Keeps reusable input rules, field paths and public names on the node. It issues no link. |
| **Create application → Compile link** | Saves the selected values and grants access to the snapshot. |
| **Temporary link** | Opens the selected values as a JSON file for review in PCP Link. |

## Try it with sample data

1. Select **Inventory** under **Offline example**. Click **Try offline sample**, then **get_stock**. The other entries show why some tools cannot run.
2. Select Oslo, check the inputs and confirm that you trust this read. Click **Run once**. The sample returns 18 canvas bags.
3. Check `warehouse` and `available`. Rename `available` to `bags` and leave the internal shelf and cost unchecked. Check the preview.
4. Choose **Create application**. If prompted, create a workspace. In the link builder, review the first page and click **Compile link**. Open the link locally. You should see `warehouse` set to `Oslo` and `bags` set to `18`. HELP lists the `stock/read` command.

If the link starts with `127.0.0.1` or `localhost`, a remote chatbot cannot reach it. Use a publicly reachable PCP node or choose **Temporary link** in the result preview. Review the JSON file in [PCP Link](sharing.md), create the link there and keep the tab open. The relay can see the shared values during delivery. This option needs a loopback dashboard or a relay on the dashboard’s own origin.

**Create application** stores the selected fields, public labels and capture time alongside your PCP database. You can narrow the visible fields for each link. Revoking a grant ends access through that link. Remove the app under **Applications → Install application** to delete its saved snapshot. To share fresh values, approve a new read and create a new application. Compiling another link for the old application shares the old data.

## Reuse a mapping

Choose **Library** under **Offline example**, then **Try offline sample → search_books**. The form comes from the tool’s own schema. Each rule covers one top-level parameter, including all of its nested values.

| Mode | What to enter for this read | What the mapping keeps |
| --- | --- | --- |
| Fixed | An owner-selected value | The value |
| Agent input | A test value for the caller | The rule only |
| Default | A fallback and optionally a test override | The fallback |
| Hidden | A private value supplied by the owner | The rule only |

Set `limit` to **Agent input** and try 3. After **Run once**, open **Columns**. Check `items[*].title` and `items[*].price`. A missing price appears as `null` at the matching position. Rename the columns if you like. Click **Save mapping**. Choose the same tool again, enter 2 and repeat the read. The preview now covers two books. Each result still needs a separate decision to share it.

The owner simulates the caller in this version. Opening an agent link cannot supply inputs or start another MCP read. Hidden inputs go to the MCP service. Check the preview for information that the service echoes back. Never put secrets into fixed values or defaults.

The node keeps one mapping per endpoint and tool in the `.mappings` directory under the application store. It includes the public names, selected paths and input rules. It omits the endpoint URL, bearer token, private inputs, simulated caller values and tool results. Reconnect with the same endpoint to restore the mapping. A changed tool schema requires review. **Delete mapping** removes the template and leaves issued links and saved applications intact.

Choose **Sensors** to try adding rows with **Add item**, changing a station code to coordinates, editing a UTC timestamp and entering a JSON options object. The server validates the inputs before calling the tool.

## Select several fields

Use **Select all** or **Clear all** across all pages of the current view. **Fields** selects individual values by position. **Columns** uses `[*]` at each list level. Both selections can be combined. If a column changes from scalar values to objects, the editor skips that column. For a smaller selection, choose a group or filter by field name. **Select matches** and **Clear matches** affect only those fields. The counter includes checked fields outside the current filter. Check the preview before sharing.

For example, in a backlog overview choose the `columns` group, search for `count` and click **Select matches** to share just the counts. Repeated names include their path, such as `columns_todo_count`. The link builder also lets you select or clear all saved fields.

In the [Backlog field test](../field-studies/mcp-backlog-2026-12-22.md), a saved mapping selected `issues[*].key` and `issues[*].title`. After the board changed, the first link still showed two tickets and a new link showed three.

Choose another tool in the catalog to replace an unsaved preview. The token stays in the current form while you switch tools. **Disconnect** clears it and discards the preview. Changing the endpoint or leaving the page also clears the form.

## Connect your server

Enter the full Streamable HTTP endpoint, for example `https://tools.example.org/mcp`. If the service accepts a bearer token, expand **Authentication** and paste just the token. Use a server you trust. Your PCP node receives the token and forwards it to that endpoint. The token stays out of the saved application and agent URLs. Check the returned data for secrets before sharing.

Choose a tool labelled `readOnlyHint: true` with supported inputs. The MCP server supplies this label. Check what the tool does before approving it. Discovery and execution each make a new connection. PCP checks the selected tool's definition before sending a single `tools/call`. Changes to its inputs, outputs or effects require another review. There is no automatic retry after a failed call.

For lists of choices, check all that apply. Leave an optional list unchecked to omit that filter. If you see **Include issue**, check it to reveal the input. Choose **Text** for a key such as `BL-42` or **Number** for `42`.

Public endpoints require HTTPS. For private addresses set `PCP_MCP_ORIGINS` on the dashboard process to a comma-separated list of exact origins. For a service on the same machine, an example is `PCP_MCP_ORIGINS=http://127.0.0.1:8000 pcp cockpit`. Plain HTTP is limited to explicitly enabled loopback addresses. In Docker, loopback means the running container. Redirects are rejected.

## Scope of 0.5.10

- Streamable HTTP with MCP 2026-07-28 discovery or 2025-11-25 initialization. JSON and request-scoped event streams are supported. This version has no stdio launcher, interactive login or background jobs.
- A discovery attempt allows up to 32 pages, 512 tools and 2 MiB. A read allows 256 KiB. Each operation has a 15-second deadline. A changed or incomplete catalog cannot trigger a call.
- The editor supports scalar types, dates, date-times, lists, objects, enums and `anyOf` or `oneOf` alternatives. Larger top-level forms (over 24 parameters), open maps and some combined schemas use a JSON editor. Local `$defs` and `definitions` references are supported. Recursive and external references, parameter headers and regular expressions are unavailable. Collections in an input are limited to 128 entries. PCP accepts structured results and plain text. When the tool declares an output schema, the structured result must match it.
- The picker shows up to 2,048 scalar fields, 128 per page. Saved applications can include all of them within 32 KiB including metadata. Unsaved previews expire on the server after ten minutes.
- The published PCP command reads the captured result. The proposed [live MCP bridge](https://pcp.cx/try/link.html) would let agents request new operations. This adapter does not publish `call/*` or `stage/*` commands.
