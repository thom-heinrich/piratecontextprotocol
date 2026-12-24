# Local service jobs

LP-05 records a local job and its batch receipt in the same transaction.
Operators can add a version to a service in the workspace LP profile and grant
`lp.services` alongside `lp.discovery`, `core.read` and `std.note`. Submission also requires
`core.write`, `nbl.batch`, and access to the note. Discovery uses
`B/lp/services`; a batch may submit a visible note with
`job/submit/{service}/{note_id}`. The submission receipt returns the job ID
and `ACCEPTED`. The submitting grant can read `B/lp/job/{id}`.

A local worker calls `pcp.jobs.run_one` with handlers keyed by service name and
version. The callback receives the note text and revision captured when the
job was submitted. It runs after the job is claimed and the claim commits.
Return `True` for known success and `False` for known failure. An exception,
including a lost service response, records `UNKNOWN`; a later worker call
does not retry that job. A process that stops after claiming leaves the job
in `RUNNING` for operator investigation. This milestone does not provide a
network service adapter or automatic reconciliation.

## Try it offline

From a checkout with the server installed, run `python examples/service_worker.py`. In the unpacked application kit run `python service_worker.py`. No listener or external service is needed. The example creates an isolated workspace, submits a note and checks that it fits in 80 characters. The same job goes from `ACCEPTED` to `SUCCEEDED`.

## Connect a worker to your own node

For a fresh local example, save this as `service.json`.

```json
{
  "workspace": "workshop",
  "directory": "urn:pcp:workshop",
  "node": "local",
  "role": "primary",
  "epoch": 1,
  "services": [
    {
      "name": "short_note",
      "description": "Check whether a note fits in 80 characters",
      "version": "1",
      "output_schema": {"type": "boolean"}
    }
  ]
}
```

With a fresh `PCP_DB_PATH`, run the following in the same shell.

```sh
pcp workspace create --slug workshop --name Workshop
pcp lp configure --workspace workshop --file service.json
pcp grant create --workspace workshop --lp services --profile rw
pcp serve --host 127.0.0.1
```

Open the private entry URL and follow **List job services**. Using that grant and a fresh nonce, submit the batch program `note/add/Meet%20at%20noon/--/job/submit/short_note/@1`. The job link in the response shows `ACCEPTED`.

In another terminal with the same server database and Python environment, run `python examples/service_worker.py --workspace workshop` once. In the kit omit `examples/`. Refresh the job link with the submitting grant. The worker processes one eligible job and exits. Long notes produce `FAILED`. A read profile can list the services but cannot submit work or inspect another grant’s jobs.

The CLI option is explicit. Existing discovery and federation links retain their permissions. Development grants using the earlier spelling `lp.jobs` are read as `lp.services`. For new grants use `lp.services`.
