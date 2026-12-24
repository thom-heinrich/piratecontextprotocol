"""Build, extract and test the public kit. Requires Python 3.11+ and uv."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "kit"
INTERFACE = "0.1"
SAMPLES = ("weather", "greetings", "counter", "relay")
TESTS = (
    "test_applications.py",
    "test_admin.py",
    "test_kit.py",
    "test_anything.py",
    "test_mcp.py",
    "test_mcp_mapping.py",
)


def run(folder, *command):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PCP_", "PYTHON")) and k != "VIRTUAL_ENV"}
    subprocess.run(command, cwd=folder, env=env, check=True)


def checksum(name, data):
    return f"{hashlib.sha256(data).hexdigest()}  {name}\n"


def collect(wheel, generated, project):
    files = {wheel.name: wheel.read_bytes(), "LICENSE": (ROOT / "LICENSE").read_bytes()}
    for name in ("README.md", "Dockerfile", "LIVE.md", "manifest.schema.json", "try_it.py", "verify.py"):
        files[name] = (KIT / name).read_bytes()
    files["service_worker.py"] = (ROOT / "examples/service_worker.py").read_bytes()
    for name in TESTS:
        files["tests/" + name] = (ROOT / "tests" / name).read_bytes()
    for sample in SAMPLES:
        folder = (ROOT / "examples" if sample in ("counter", "relay") else generated) / sample
        for name in ("manifest.yaml", "handlers.py"):
            data = (folder / name).read_bytes()
            if name == "manifest.yaml":
                if data.startswith(b"# yaml-language-server:"):
                    data = data.partition(b"\n")[2]
                data = b"# yaml-language-server: $schema=../manifest.schema.json\n" + data
            files[sample + "/" + name] = data
    # Resolve links for the extracted kit independently of the repository homepage.
    readme = files["README.md"].decode()
    readme = readme.replace("](../docs/", "](docs/").replace("](../LICENSE)", "](LICENSE)")
    readme = readme.replace("](docs/deployment/owner.md)", "](ADMIN.md)")
    files["README.md"] = readme.encode()
    owner = (ROOT / "docs/deployment/owner.md").read_text("utf-8")
    files["ADMIN.md"] = owner.replace("](../applications/", "](docs/applications/").encode()
    for guide_name in ("anything", "sharing", "mcp", "lp-jobs"):
        name = f"docs/applications/{guide_name}.md"
        data = (ROOT / name).read_bytes()
        files[name] = data.replace(b"../deployment/owner.md", b"../../ADMIN.md")
    backlog = "docs/field-studies/mcp-backlog-2026-12-22.md"
    files[backlog] = (ROOT / backlog).read_bytes()
    guide_path = "docs/applications/application-interface.md"
    guide = (ROOT / guide_path).read_text("utf-8")
    guide = guide.replace("../deployment/owner.md", "../../ADMIN.md")
    guide = guide.replace("../../src/pcp/applications/weather/", "../../weather/")
    guide = guide.replace("[native Workspace](../../src/pcp/applications/workspace/)", "native Workspace")
    files[guide_path] = guide.replace("../../kit/", "../../").encode()
    for suffix in ("md", "json"):
        name = f"docs/field-studies/browser-pair-2026-12-21.{suffix}"
        data = (ROOT / name).read_bytes()
        files[name] = data.replace(b"../../kit/LIVE.md", b"../../LIVE.md") if suffix == "md" else data
    files["requirements.txt"] = f"./{wheel.name}\n".encode()
    files["requirements-dev.txt"] = (
        "-r requirements.txt\n" + "\n".join(project["optional-dependencies"]["dev"]) + "\n"
    ).encode()
    files["SHA256SUMS"] = "".join(checksum(n, d) for n, d in sorted(files.items())).encode()
    return files


def validate_wheel(wheel):
    with zipfile.ZipFile(wheel) as package:
        # Only application code, manifests and explicitly supported cockpit assets belong in the wheel.
        for name in package.namelist():
            file = Path(name)
            if file.is_absolute() or ".." in file.parts:
                raise ValueError(f"Bad archive path: {name}")
            if file.parts[0].endswith(".dist-info"):
                continue
            asset = name.startswith("pcp/cockpit/static/") and file.suffix in {
                ".js",
                ".css",
                ".svg",
                ".html",
                ".txt",
                ".woff",
                ".webp",
            }
            if not name.startswith("pcp/") or not (
                file.suffix == ".py" or file.name == "manifest.yaml" or asset
            ):
                raise ValueError(f"Unexpected wheel member: {name}")


def release(out):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    with TemporaryDirectory(prefix="pcp-kit-") as directory:
        tmp = Path(directory)
        run(ROOT, "uv", "build", "--wheel", "--out-dir", str(tmp))
        wheel = tmp / f"pcp_server-{project['version']}-py3-none-any.whl"
        validate_wheel(wheel)
        # Generate the same two starter projects end users receive from the CLI.
        env = tmp / "env"
        run(tmp, "uv", "venv", "--python", sys.executable, str(env))
        python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        run(tmp, "uv", "pip", "install", "--python", str(python), str(wheel))
        for name in ("weather", "greetings"):
            run(tmp, python, "-I", "-m", "pcp.cli", "app", "init", name)
        archive = tmp / f"pcp-application-kit-{INTERFACE}.zip"
        with zipfile.ZipFile(archive, "w") as stream:
            for name, data in sorted(collect(wheel, tmp, project).items()):
                info = zipfile.ZipInfo(name, date_time=(2020, 2, 2, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                stream.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
        extracted = tmp / "unpacked"
        with zipfile.ZipFile(archive) as stream:
            stream.extractall(extracted)
        run(extracted, python, "-I", "verify.py")
        for sample in SAMPLES:
            run(extracted, python, "-I", "-m", "pcp.cli", "app", "check", sample, "--smoke")
        run(extracted, "uv", "pip", "install", "--python", str(python), "-r", "requirements-dev.txt")
        run(extracted, python, "-I", "-m", "pytest", "-q", "--tb=short", "tests")
        out.mkdir(parents=True, exist_ok=True)
        for path in (wheel, archive):
            dest = out / path.name
            shutil.copyfile(path, dest)
            digest = checksum(path.name, path.read_bytes())
            (out / (path.name + ".sha256")).write_text(digest, encoding="ascii")
            print(digest, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    release(parser.parse_args().out.resolve())
