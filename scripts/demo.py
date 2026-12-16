#!/usr/bin/env python3
"""Launch a separate, persistent desktop workspace for recording demos."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import socket
import subprocess
import sys
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEMO_ROOT = ROOT / ".run" / "recording-demo"
FRONTEND_PORTS = range(5310, 6310)
BACKEND_PORTS = range(18765, 19765)


def port_is_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def read_profiles() -> list[tuple[Path, dict[str, int]]]:
    profiles = DEMO_ROOT / "profiles"
    result = []
    for config_file in profiles.glob("*/profile.json"):
        try:
            config = json.loads(config_file.read_text(encoding="utf-8"))
            if not isinstance(config, dict):
                raise ValueError("录制环境配置必须是对象")
            frontend_port = config.get("frontend_port")
            backend_port = config.get("backend_port")
            if type(frontend_port) is not int or frontend_port not in FRONTEND_PORTS:
                raise ValueError("录制环境前端端口无效")
            if backend_port is not None and (
                type(backend_port) is not int or backend_port not in BACKEND_PORTS
            ):
                raise ValueError("录制环境后端端口无效")
            result.append((config_file, config))
        except (OSError, ValueError, TypeError):
            raise SystemExit(f"无法读取录制环境配置：{config_file}")
    return result


def choose_port(port_range: range, used_ports: set[int]) -> int:
    port = next(
        (value for value in port_range if value not in used_ports and port_is_available(value)),
        None,
    )
    if port is None:
        raise SystemExit("没有可用的录制环境端口。")
    return port


def save_profile_config(path: Path, config: dict[str, int]) -> None:
    temporary_path = path.with_suffix(".json.tmp")
    temporary_path.write_text(json.dumps(config), encoding="utf-8")
    temporary_path.replace(path)


def create_profile() -> Path:
    profiles = DEMO_ROOT / "profiles"
    profiles.mkdir(parents=True, exist_ok=True)
    existing_profiles = read_profiles()
    frontend_ports = {config["frontend_port"] for _, config in existing_profiles if "frontend_port" in config}
    backend_ports = {config["backend_port"] for _, config in existing_profiles if "backend_port" in config}
    frontend_port = choose_port(FRONTEND_PORTS, frontend_ports)
    backend_port = choose_port(BACKEND_PORTS, backend_ports)
    profile = profiles / uuid.uuid4().hex
    profile.mkdir()
    save_profile_config(profile / "profile.json", {
        "frontend_port": frontend_port,
        "backend_port": backend_port,
    })
    (DEMO_ROOT / "current").write_text(profile.name, encoding="utf-8")
    return profile


def current_profile(fresh: bool) -> Path:
    current_file = DEMO_ROOT / "current"
    if fresh or not current_file.exists():
        return create_profile()
    name = current_file.read_text(encoding="utf-8").strip()
    if len(name) != 32 or any(char not in "0123456789abcdef" for char in name):
        raise SystemExit("录制环境配置无效，请检查 .run/recording-demo/current。")
    profile = DEMO_ROOT / "profiles" / name
    if not (profile / "profile.json").is_file():
        raise SystemExit(f"找不到当前录制环境：{profile}")
    return profile


def profile_ports(profile: Path) -> tuple[int, int]:
    config_path = profile / "profile.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        frontend_port = config["frontend_port"]
        if type(frontend_port) is not int or frontend_port not in FRONTEND_PORTS:
            raise ValueError("前端端口无效")
    except (OSError, ValueError, KeyError, TypeError):
        raise SystemExit(f"无法读取录制环境配置：{config_path}")

    if not port_is_available(frontend_port):
        raise SystemExit(f"录制前端端口 {frontend_port} 已被占用，请关闭占用它的程序后重试。")

    used_backend_ports = {
        item["backend_port"]
        for path, item in read_profiles()
        if path != config_path and "backend_port" in item
    }
    backend_port = config.get("backend_port")
    if (
        type(backend_port) is not int
        or backend_port not in BACKEND_PORTS
        or backend_port == frontend_port
        or backend_port in used_backend_ports
        or not port_is_available(backend_port)
    ):
        backend_port = choose_port(BACKEND_PORTS, used_backend_ports | {frontend_port})
        config["backend_port"] = backend_port
        save_profile_config(config_path, config)

    return frontend_port, backend_port


def main() -> int:
    parser = argparse.ArgumentParser(description="启动隔离的 AiReadLab 录制环境")
    parser.add_argument("--fresh", action="store_true", help="新建空白录制环境，保留之前的录制数据")
    args = parser.parse_args()

    DEMO_ROOT.mkdir(parents=True, exist_ok=True)
    with (DEMO_ROOT / "launch.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("录制环境已经打开，请先退出已有的录制窗口。")

        profile = current_profile(args.fresh)
        frontend_port, backend_port = profile_ports(profile)

        csp = (
            "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' asset: data: blob: "
            f"http://127.0.0.1:{backend_port} http://localhost:{backend_port}; "
            "font-src 'self' data:; connect-src 'self' ipc: http://ipc.localhost "
            "http://127.0.0.1:* http://localhost:* https:; worker-src 'self' blob:; "
            "child-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'self'; form-action 'none'"
        )
        config = {
            "identifier": "local.paper-read-agent.recording-demo",
            "build": {
                "beforeDevCommand": f"npm run dev -- --port {frontend_port} --strictPort",
                "devUrl": f"http://127.0.0.1:{frontend_port}",
            },
            "app": {"security": {"csp": csp}},
        }
        config_file = profile / "tauri.demo.json"
        config_file.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

        env = os.environ.copy()
        tool_dirs = [str(Path.home() / ".cargo" / "bin"), str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin"]
        env["PATH"] = os.pathsep.join([*tool_dirs, env.get("PATH", "")])
        env["PAPER_AGENT_DATA_DIR"] = str(profile / "data")
        env["PAPER_AGENT_BACKEND_PORT"] = str(backend_port)
        env["PAPER_AGENT_MENDELEY_REDIRECT_URI"] = f"http://127.0.0.1:{backend_port}/mendeley/oauth/callback"
        env["PAPER_AGENT_REQUIRE_NEW_BACKEND"] = "1"
        env["PAPER_AGENT_USE_PROJECT_BACKEND"] = "1"
        env["VITE_API_BASE"] = f"http://127.0.0.1:{backend_port}"
        env["PAPER_AGENT_PROJECT_ROOT"] = str(ROOT)
        env.pop("PAPER_AGENT_BACKEND_EXECUTABLE", None)

        print(f"录制数据目录：{profile / 'data'}", flush=True)
        print(f"浏览器录制地址：http://127.0.0.1:{frontend_port}", flush=True)
        print(f"录制后端端口：{backend_port}", flush=True)
        print("关闭应用窗口后可重新打开，录制数据会保留。", flush=True)
        return subprocess.call(
            ["npm", "run", "tauri:dev", "--", "--config", str(config_file)],
            cwd=ROOT,
            env=env,
        )


if __name__ == "__main__":
    sys.exit(main())
