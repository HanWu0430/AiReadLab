from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .schema import CustomToolSpec, SkillDefinition, compute_skill_code_fingerprint, is_safe_relative_entry


class SkillScriptError(RuntimeError):
    pass


def _resolve_python_executable(configured_python: str = "") -> str:
    if configured_python and Path(configured_python).exists():
        return configured_python
    if not getattr(sys, "frozen", False) and sys.executable:
        return sys.executable
    for candidate in ("python3", "python"):
        found = shutil.which(candidate)
        if found:
            return found
    raise SkillScriptError(
        "当前为独立桌面环境且未找到系统 Python；请在设置中配置自定义 Python 路径，或使用 shell/可执行程序脚本。"
    )


def _build_command(
    tool: CustomToolSpec,
    script_path: Path,
    configured_python: str = "",
) -> list[str]:
    runtime = tool.runtime.lower()
    if runtime == "python":
        return [_resolve_python_executable(configured_python), str(script_path)]
    if runtime == "sh":
        shell_bin = shutil.which("bash") or shutil.which("sh")
        if not shell_bin:
            raise SkillScriptError("未在本机找到 bash 或 sh 运行时。")
        return [shell_bin, str(script_path)]
    if runtime == "node":
        node_bin = shutil.which("node")
        if not node_bin:
            raise SkillScriptError("未在本机找到 Node.js 运行时。")
        return [node_bin, str(script_path)]
    if runtime == "executable":
        return [str(script_path)]
    raise SkillScriptError(f"不支持的脚本运行时：{tool.runtime}")


async def execute_skill_script_tool(
    skill: SkillDefinition,
    tool: CustomToolSpec,
    arguments: dict[str, Any],
    context: dict[str, Any],
    expected_sha256: str | None,
    configured_python: str = "",
) -> dict[str, Any]:
    if not skill.skill_dir:
        raise SkillScriptError(f"Skill `{skill.id}` 缺少目录路径，无法运行脚本工具。")
    skill_dir = Path(skill.skill_dir)

    # Re-verify SHA-256 fingerprint right before execution to prevent post-trust tampering.
    _, _, live_sha256 = compute_skill_code_fingerprint(skill_dir, skill.custom_tools)
    if not expected_sha256 or live_sha256 != expected_sha256:
        raise SkillScriptError(
            f"Skill `{skill.id}` 的脚本文件尚未通过信任审核或已在磁盘上发生变更，请重新审核源码并信任后再执行。"
        )

    script_path = is_safe_relative_entry(skill_dir, tool.entry)
    if script_path is None or not script_path.is_file():
        raise SkillScriptError(f"自定义工具 `{tool.name}` 的脚本路径不存在或越界：{tool.entry}")

    cmd = _build_command(tool, script_path, configured_python=configured_python)
    payload = {
        "tool": tool.name,
        "skillId": skill.id,
        "arguments": arguments,
        "context": context,
    }
    stdin_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["AIREADLAB_SKILL_ID"] = skill.id
    env["AIREADLAB_SKILL_DIR"] = str(skill_dir)
    if context.get("dataDir"):
        env["AIREADLAB_DATA_DIR"] = str(context["dataDir"])

    kwargs: dict[str, Any] = {}
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(skill_dir),
        env=env,
        **kwargs,
    )
    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(stdin_bytes),
            timeout=float(tool.timeout_sec),
        )
    except asyncio.TimeoutError as exc:
        try:
            proc.kill()
            await proc.wait()
        except Exception:
            pass
        raise SkillScriptError(f"自定义工具 `{tool.name}` 执行超时（超过 {tool.timeout_sec} 秒）。") from exc

    stdout_text = stdout_bytes.decode("utf-8", "replace").strip()
    stderr_text = stderr_bytes.decode("utf-8", "replace").strip()

    if proc.returncode != 0:
        detail = stderr_text[:600] or stdout_text[:600] or f"退出码 {proc.returncode}"
        raise SkillScriptError(f"自定义工具 `{tool.name}` 执行失败：{detail}")

    if not stdout_text:
        return {"ok": True, "summary": f"脚本 `{tool.name}` 执行成功（无输出）。", "data": None}

    try:
        parsed = json.loads(stdout_text)
        if isinstance(parsed, dict):
            return parsed
        return {"ok": True, "summary": f"脚本 `{tool.name}` 返回结果。", "data": parsed}
    except json.JSONDecodeError:
        return {
            "ok": True,
            "summary": f"脚本 `{tool.name}` 返回文本输出（{len(stdout_text)} 字符）。",
            "data": stdout_text[:8_000],
        }
