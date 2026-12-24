# Local service jobs

LP-05 records a local job and its batch receipt in the same transaction.
Operators can add a version to a service in the workspace LP profile and grant
`lp.jobs` alongside `lp.discovery` and `core.read`. Submission also requires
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
