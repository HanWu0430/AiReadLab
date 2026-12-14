from __future__ import annotations

"""Build the Paper Read Agent desktop backend sidecar with PyInstaller.

Usage (activate the project .venv first, or run with its Python directly):

    python scripts/build_backend.py            # build + smoke test the binary
    python scripts/build_backend.py --no-smoke # build only

The output lands in `src-tauri/paper-agent-backend/`, which matches the
lookup order implemented in `src-tauri/src/backend.rs`:

    <resource dir>/paper-agent-backend/paper-agent-backend(.exe)
    <resource dir>/paper-agent-backend(.exe)

and is referenced by `bundle.resources` in `src-tauri/tauri.conf.json`.
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_NAME = "paper-agent-backend"
DIST_DIR = ROOT / "src-tauri" / BACKEND_NAME
WORK_DIR = ROOT / "build" / "pyinstaller"
ENTRY = ROOT / "backend" / "app" / "desktop_server.py"


def executable_path() -> Path:
    return DIST_DIR / (f"{BACKEND_NAME}.exe" if os.name == "nt" else BACKEND_NAME)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-smoke",
        action="store_true",
        help="skip the post-build /health smoke test of the frozen binary",
    )
    return parser.parse_args(argv)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def build() -> Path:
    try:
        import PyInstaller  # noqa: F401
    except ImportError as error:
        raise SystemExit(
            "PyInstaller is not installed in the active Python environment. "
            "Install it with `python -m pip install pyinstaller` (use the project .venv Python), "
            "then re-run this script."
        ) from error

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        BACKEND_NAME,
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(WORK_DIR),
        "--specpath",
        str(WORK_DIR),
        "--paths",
        str(ROOT),
        # uvicorn imports its loop implementations lazily; force collection so the
        # frozen backend keeps the same performance profile as the dev server.
        "--hidden-import",
        "httptools",
        "--hidden-import",
        "yaml",
        *(["--hidden-import", "uvloop"] if sys.platform != "win32" else []),
        str(ENTRY),
    ]
    subprocess.check_call(command, cwd=str(ROOT))

    binary = executable_path()
    if not binary.is_file():
        raise RuntimeError(f"PyInstaller finished but the expected binary was not found: {binary}")
    return binary


def smoke_test(binary: Path) -> None:
    """Start the frozen backend on an ephemeral port with a temp data dir, poll /health, then stop it.

    The /settings probe only reads secret *presence* (via secretsBackend) and
    never writes to the OS keychain, so the smoke run leaves no credentials
    behind on the build machine.
    """
    import shutil
    import tempfile

    port = _free_port()
    data_dir = Path(tempfile.mkdtemp(prefix="paper-agent-smoke-"))
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PAPER_AGENT_DATA_DIR"] = str(data_dir)
    env["PAPER_AGENT_BACKEND_PORT"] = str(port)
    # The frozen backend should not depend on any source checkout or site-packages.
    env["PYTHONPATH"] = ""

    process = subprocess.Popen(
        [str(binary), "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 60
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                output, _ = process.communicate()
                raise RuntimeError(
                    f"Frozen backend exited early with code {process.returncode}.\n{output[-2000:]}"
                )
            try:
                with urllib.request.urlopen(f"{url}/health", timeout=2) as response:
                    if response.status == 200:
                        body = response.read().decode("utf-8", "replace")
                        health = json.loads(body)
                        assert health.get("status") == "ok", f"unexpected /health payload: {body}"
                        reported_dir = Path(str(health.get("dataDir", ""))).resolve()
                        expected_dir = data_dir.resolve()
                        assert reported_dir == expected_dir, (
                            f"/health should report the smoke data dir ({expected_dir}), got: {body}"
                        )
                        print(f"smoke OK: {url}/health -> {body.strip()}")
                        break
            except (OSError, AssertionError, ValueError) as error:
                last_error = error
                time.sleep(0.5)
        else:
            raise RuntimeError(f"Timed out waiting for frozen backend /health: {last_error}")

        with urllib.request.urlopen(f"{url}/settings", timeout=5) as response:
            settings = json.loads(response.read().decode("utf-8", "replace"))
        backend_label = settings.get("secretsBackend")
        assert backend_label == "database", f"unexpected secretsBackend: {backend_label!r}"
        print(f"smoke OK: /settings secretsBackend={backend_label}")
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        shutil.rmtree(data_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    binary = build()
    print(f"built: {binary} ({binary.stat().st_size / 1024 / 1024:.1f} MiB)")
    if not args.no_smoke:
        smoke_test(binary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
