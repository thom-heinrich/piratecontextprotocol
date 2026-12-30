# Contributing to Pirate Context Protocol

For a protocol change, identify the affected profile and section of the [technical specification](docs/specification/pcp-0.5-rev4.md). For an application, a small manifest and a working handler are a useful starting point. The [examples](examples/README.md) run locally.

## Development

Use Python 3.11 or newer. From a clean checkout with uv on your path, run the following commands on a POSIX host.

```sh
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest -q
uvx ruff@0.17.8 check src tests tools kit experiments examples desktop/tools desktop/tests
uvx ruff@0.17.8 format --check src tests tools kit experiments examples desktop/tools desktop/tests
```

Keep the editable install for the full suite. It lets Freebotter load the checked-in memory table from `desktop/models/`. The standalone server wheel runs without this resource and is tested separately by the kit builder.

The suite runs against synthetic grants in temporary databases. The Rev. 4 cases in `tests/fixtures/rev4` include 90 parser vectors and 14 HTML or Markdown bodies. Set `PCP_KIT_ROOT` only to compare against another complete copy. Pandoc enables an additional plain-text rendering check if installed.

Keep new examples reproducible with a local node. Explain the behavior before and after the change, add a focused test and update the [relevant guide](docs/README.md). Run examples only with synthetic data. Remove capability URLs, contact profiles and private contents from screenshots or reports. A single browser trial can support an observation about that client and mode.

## Desktop changes

Develop the shared Tauri interface under `desktop/ui` and the session and reader behavior in `pcp.desktop`. Keep file and memory rules in `pcp.desktop_data`. The Rust host owns native dialogs, clipboard and private child-process pipes. Keep shared capture and permission checks in `pcp.desktop_screen`. Window adapters use the same local selection, preview and read interface. Only the macOS window helper requires Swift. Each platform uses the same desktop protocol and the same user interface. Add new functionality to that shared path and cover it in the common test matrix.

In an activated development environment, install the desktop dependencies and run the browser checks.

```sh
uv pip install -e '.[desktop,dev]' playwright
python -m playwright install chromium
python desktop/tests/browser.py
python desktop/tests/browser_preview.py
python desktop/tests/browser_contrast.py
python desktop/tests/links.py
```

The [desktop workflow](.github/workflows/desktop.yml) runs the shared tests, browser checks, packaging and Rust checks for each target. Use the [desktop guide](desktop/README.md#build-from-source) to build the installer for the current host. Use a disposable workspace and a test display. Never point automated capture tests at a personal desktop.

Keep installer outputs, local profiles, screen recordings, signing credentials and build directories out of commits. Freebotter uses its own version in the Tauri configuration, Rust manifest and lockfile. A desktop version change does not require changing the PCP server version.

## Check a release locally

Run the checkout check after staging the intended files. It checks tracked paths and local documentation links. Review the diff for private content as well, since filenames alone cannot identify credentials.

```sh
.venv/bin/python tools/check_release.py --checkout
uv build --out-dir dist
.venv/bin/python tools/build_kit.py --out dist
.venv/bin/python tools/check_release.py dist
```

The kit builder uses uv to install the wheel in a new environment. It checks all four sample applications and runs the extracted kit's tests. The release checker inspects the source distribution, wheel and ZIP and verifies documentation links. Use a fresh output directory when comparing a new release. These commands do not upload artifacts.

Run the [Docker first start](docs/deployment/docker.md#first-start) against an empty volume, restart and verify that the same workspace is still present. The GitHub workflow uses a separate Compose project for this test.

## Submit a pull request

1. Fork the repository on GitHub and clone your fork. Keep the original repository as the `upstream` remote:
   ```sh
   git clone https://github.com/YOUR-USERNAME/piratecontextprotocol.git
   cd piratecontextprotocol
   git remote add upstream https://github.com/thom-heinrich/piratecontextprotocol.git
   git fetch upstream
   ```
2. Create a focused branch from the current upstream default branch:
   ```sh
   git switch -c descriptive-change-name upstream/main
   ```
3. Make the change, add or update focused tests where appropriate, and run the relevant checks above. Review the complete diff:
   ```sh
   git diff --check
   git diff
   ```
4. Push the branch to your fork and open a pull request against `thom-heinrich/piratecontextprotocol:main`:
   ```sh
   git push -u origin descriptive-change-name
   ```
   Explain the problem, the change, and the checks you ran. Link related issues and mention anything you could not test.
5. Keep the pull request focused. Do not include generated build outputs, credentials, capability URLs, personal data or unrelated formatting changes.
