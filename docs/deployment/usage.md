# Optional usage counters

A public host can count requests by hour in **Developer → Usage** in the authenticated admin dashboard. Ordinary installations have this feature disabled. There is no client script, tracking cookie or visitor ID. A request can be repeated or automated, so these numbers cannot tell you how many people visited.

## Local setup

Run one collector per installation on a Unix host. Create a private directory for its socket and a separate one for the report. With the server installed, start the collector in a separate terminal.

```sh
umask 077
mkdir -p .pcp-counts/socket .pcp-counts/report
export PCP_USAGE_SOCKET="$PWD/.pcp-counts/socket/events"
export PCP_USAGE_FILE="$PWD/.pcp-counts/report/usage.json"
python -m pcp.usage_collector
```

Set the same variables on the PCP node. Only the authenticated web admin serves the report. Point the temporary workspace and file relay services at the same socket with `PCP_USAGE_SOCKET`. They do not need access to the report. In containers, share just the socket directory with producers and mount the report directory read-only on the admin node. Only the collector needs write access to the directories. Do not mount either directory under a public web root. Optional public repository counts require `PCP_USAGE_REPO=owner/repository` on the collector. This sends a fixed GitHub API request every ten minutes with no visitor data.

Keep the socket directory restricted to trusted producers. The collector accepts only predefined event and client labels plus a small integer. An example datagram is `home browser 1`. Page and download counts require a web server that maps successful requests to these labels before sending them. Exclude health probes, asset requests, previews and private routes. Never send URLs, headers, access tokens or user text. The built-in senders are best effort and do not wait for the collector.

## Interpretation

Choose 24 hours, 7 days or 30 days. The report retains up to 720 hourly buckets including the current hour, with GitHub samples in the same window. The collector removes old buckets while running and at restart. Keep its data directory out of long-lived backups. On decommissioning, remove the report directory when it is no longer needed.

The workspace counts overlap. A space can be created in one hour, opened in a later hour and used through both the form and shared links. The first successful operation outside the form counts once per workspace under **Via link**. Client labels come from request hints and cannot prove identity. The optional GitHub counts are snapshots. Gaps and collector downtime can make totals incomplete.
