# Example applications

Install the server from the [repository root](../README.md#quickstart). With that virtual environment active, run one example at a time.

| Command from the repository root | What to try |
| --- | --- |
| `python kit/try_it.py weather` | Read Hamburg, then follow the Lisbon link in NEXT. The [weather data](../src/pcp/applications/weather/) is synthetic. |
| `python kit/try_it.py greetings` | Follow the greeting for the crew. Use `pcp app init greetings` to copy an editable starter to the current directory. |
| `python kit/try_it.py counter` | Run the [counter](counter/) increment once. Repeat the same URL and verify that the total stays unchanged. |
| `python kit/try_it.py relay` | Give separate [Relay](relay/) links to two browsers. Try the [freight exercise](../kit/LIVE.md). |

The launcher prints private loopback URLs valid for 30 minutes. Press Ctrl+C to discard the temporary database. Keep the listener running while testing.

## Run a local service job

Run `python examples/service_worker.py` from the repository root. The worker checks the length of a synthetic note, prints the same job ID with `ACCEPTED` and `SUCCEEDED`, then removes its temporary database. [Connect the worker to a workspace](../docs/applications/lp-jobs.md).

## Install an example permanently

Run these commands in the repository root with the same environment as your server. Use a fresh workspace slug.

```sh
pcp workspace create --slug sandbox --name Sandbox
pcp app check ./examples/counter --smoke
pcp app install ./examples/counter
pcp grant create --workspace sandbox --application counter --pcp-version 0.5 --profile rw
pcp serve --host 127.0.0.1
```

Open the printed entry in a local browser. Anyone with that link can change the counter. To give another person read access, issue a separate grant with `--profile read`.

The [interface guide](../docs/applications/application-interface.md) explains parameters and transactions. Application handlers run with the node's permissions. Check and install trusted code only.
