# Temporary PCP workspaces

[Start a workspace](https://pcp.cx/#demo) on the public test service. No account or payment is needed. Use synthetic text only. Each workspace has one read-only link and a separate read/write link. Anyone holding one sees all shared content and gets the same permissions as the original recipient.

The service runs a single PCP 0.5 process. Each workspace has a private in-memory SQLite database and independent capabilities. Access ends 60 minutes after creation, on early deletion or if the process stops. The creator's tab keeps the control key in session storage. Closing the tab can lose the controls. It does not extend the session or end existing links.

The limits are 80 simultaneous workspaces, six creations per IP address per ten minutes and 40 committed write batches per workspace. A batch has up to five operations. Existing receipts and reads remain available after the write budget runs out. Each text input accepts at most 1,024 UTF-8 bytes within the 2,000-byte URL budget. The application allows notes, tasks and board messages. It has no upload route, application installer or access to the private node database.

## Verify an agent's first write

Choose **Create workspace** to follow the steps below, or **Try with sample data** to start with an invented note and a task. Choose a prompt for any web chat, ChatGPT or Claude. Selecting a prompt does not contact a provider.

**Link opened** means a successful request reached the server. Your own preview can trigger it. **First write received** means a batch was saved via the write link outside the workspace form. The form marks its own requests with a display hint. Neither signal identifies the sender. These flags disappear with the workspace.

1. [Start a workspace](https://pcp.cx/#demo). Type an invented note such as "Invented: pick up stamps" and click **Add note**. It appears once in the list under **Your workspace**.
2. Click **Read only**, then **Copy for chat**, and paste the prompt and link into a chat with web access. The prompt only asks the chat to summarize what it reads, and a read-only link carries no write permission, so the item list and the "v1 · 1 of 40 writes" line from step 1 should look the same after the chat answers.
3. Start a fresh chat. This time click **Read and write**, then **Copy for chat**, and paste that prompt and link instead. It asks the agent to add one short note confirming what it understood, and the link now carries write permission.
4. After the chat replies, check **Your workspace** again (click **Refresh** if it has not updated on its own). The write count should have gone up by one, and a new "Note" item with the agent's text should appear exactly once in the list, not duplicated.
5. If the chat only describes a link or an action instead of opening it, nothing happens here: PCP writes happen when a link is actually requested, not when an agent talks about one. An unchanged write count and item list, with no new note, means the write is still only proposed.
6. Click **Delete workspace** to stop both links now that the test is done.

## Run locally

Install the [PCP server](https://pcp.cx/try#source) and its dependencies in a Python 3.11+ environment. For a service-only test, use a fresh directory and run these commands from the example folder.

```sh
python -m pip install pytest httpx
python -m pytest -q test_spaces.py
SPACE_ORIGIN=http://127.0.0.1:8791 python server.py
```

The process listens on loopback by default. It serves the workspace API and agent links. To build a page, put `panel.html` in an element with id `demoPage` and load `workspace.css` and `workspace.js` after the markup. Include the standard browser rule `[hidden]{display:none!important}`. Use the same origin for your page and the API. The included interface refreshes while the page fragment is `#demo`. The host website supplies the typography and color variables.

For the container example, build the image from the extracted server source with `docker build -t pcp-server:0.5.10 .`. Create an internal network named `pcp` and connect your reverse proxy to it. In this directory set `SPACE_ORIGIN` to the public HTTPS origin and run `docker compose up -d --wait`. The Caddy fragment preserves raw paths, overwrites client IP headers and excludes workspace URLs from routine access logs. Do not expose the container port directly. The container uses one worker, has a read-only root and mounts only the server script.

## Interfaces

The browser uses same-origin, empty POST requests to `/play/api/new`, `/play/api/state` and `/play/api/delete`. Send `X-PCP-Space: 1` and, for state and deletion, the private `X-PCP-Owner` value returned on creation. Never give that value to an agent. The browser does not need a registered user or admin account.

Agents use ordinary PCP links under `/play/0.5/{cap}` with GET, HEAD, HELP, fresh nonces and write receipts. A new workspace starts empty. Never log the full paths. Ending a share cannot recall copies made by a recipient.

## Optional moderation on pcp.cx

Use **Report abuse** on a workspace or file share to report an issue. The W- or F-code identifies one share without giving the operator or reporter an access link. The report form returns a separate private receipt. Reports stay in a separate inbox for seven days. The operator reviews them under **Admin → Reports**. An operator can stop just that share and record a reason. The demo has no restore operation. Use invented text only and never put private links in a report.

PCP Server 0.5.10 includes the reporting service and dashboard controls. Reporting is off by default. To enable it, use the same server version for the node, relay, workspace service and inbox.

Run `python -m pcp.reports` with a dedicated private directory at `/reports` and the site origin in `SPACE_ORIGIN`. Use separate random secret files with 48 random bytes each encoded as unpadded base64url. Pass the review file path as `PCP_REVIEW_KEY` only to the authenticated node and inbox, and the block file path as `PCP_BLOCK_KEY` only to the inbox and ephemeral services.

Keep the three internal services on a private network. The inbox uses `pcp-spaces:8791` and `pcp-link:8790`. The admin uses `pcp-reports:8792`. Expose only the exact report submission and status path `/report/api`, strip internal headers and replace the forwarded address at the trusted edge.

Provide your own report page, terms, privacy notice and contact address. The inbox does not send mail. Monitor it and send acknowledgements and decisions when contact details are available.
