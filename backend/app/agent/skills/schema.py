from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..models import VALID_SCOPES


SKILL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")
SLASH_RE = re.compile(r"^/[a-z0-9][a-z0-9_-]{0,31}$")
VALID_RUNTIMES = {"python", "sh", "node", "executable"}

KNOWN_TOOL_GROUPS = {
    "meta",
    "paper_read",
    "annotations_read",
    "report_read",
    "library_read",
    "knowledge_read",
    "discovery_read",
    "annotation_propose",
    "report_propose",
    "library_propose",
    "discovery_propose",
    "topic_propose",
}

KNOWLEDGE_ONLY_GROUPS = {"knowledge_read", "topic_propose"}


@dataclass
class CustomToolSpec:
    name: str
    description: str
    runtime: str
    entry: str
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    timeout_sec: int = 30
    risk_level: str = "custom_script"

    def to_api(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "runtime": self.runtime,
            "entry": self.entry,
            "parameters": self.parameters,
            "timeoutSec": self.timeout_sec,
            "riskLevel": self.risk_level,
        }


@dataclass
class SkillDefinition:
    id: str
    name: str
    description: str
    body: str
    version: str = "1.0.0"
    author: str = "builtin"
    scopes: list[str] = field(default_factory=lambda: ["paper", "topic", "library", "global"])
    requires_knowledge_mode: bool = False
    slash: str | None = None
    quick_action: bool = False
    tool_groups: list[str] = field(default_factory=list)
    allowed_tools: list[str] = field(default_factory=list)
    max_steps: int = 6
    model_tier: str | None = None  # optional: 'fast' | 'balanced' | 'reasoning'
    custom_tools: list[CustomToolSpec] = field(default_factory=list)
    source: str = "builtin"  # 'builtin' | 'user' | 'user_override'
    enabled: bool = True
    file_path: str | None = None
    skill_dir: str | None = None
    raw_markdown: str = ""
    has_code: bool = False
    code_files: list[str] = field(default_factory=list)
    content_sha256: str | None = None
    trust_status: str = "not_required"  # 'not_required' | 'untrusted' | 'trusted' | 'modified'
    trusted_at: str | None = None
    validation_errors: list[str] = field(default_factory=list)
    validation_warnings: list[str] = field(default_factory=list)

    def to_api(self, include_body: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "scopes": list(self.scopes),
            "requiresKnowledgeMode": self.requires_knowledge_mode,
            "slash": self.slash,
            "quickAction": self.quick_action,
            "toolGroups": list(self.tool_groups),
            "allowedTools": list(self.allowed_tools),
            "maxSteps": self.max_steps,
            "modelTier": self.model_tier,
            "customTools": [tool.to_api() for tool in self.custom_tools],
            "source": self.source,
            "enabled": self.enabled,
            "hasCode": self.has_code,
            "codeFiles": list(self.code_files),
            "contentSha256": self.content_sha256,
            "trustStatus": self.trust_status,
            "trustedAt": self.trusted_at,
            "validationErrors": list(self.validation_errors),
            "validationWarnings": list(self.validation_warnings),
            "filePath": self.file_path,
        }
        if include_body:
            payload["body"] = self.body
            payload["rawMarkdown"] = self.raw_markdown or render_skill_markdown(self)
        return payload


def is_safe_relative_entry(skill_dir: Path, rel_entry: str) -> Path | None:
    raw = str(rel_entry or "").strip()
    if not raw or raw.startswith("/") or raw.startswith("\\") or ".." in Path(raw).parts:
        return None
    try:
        base = skill_dir.resolve()
        target = (base / raw).resolve()
        target.relative_to(base)
        return target
    except Exception:
        return None


def parse_frontmatter(raw_markdown: str) -> tuple[dict[str, Any], str, list[str]]:
    errors: list[str] = []
    text = (raw_markdown or "").lstrip("\ufeff")
    if not text.startswith("---"):
        return {}, text.strip(), ["SKILL.md 必须以 `---` 开头的 YAML Frontmatter 区块声明元数据。"]
    lines = text.splitlines()
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text.strip(), ["YAML Frontmatter 缺少结束分隔符 `---`。"]
    frontmatter_str = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :]).strip()
    try:
        loaded = yaml.safe_load(frontmatter_str)
    except yaml.YAMLError as exc:
        return {}, body, [f"YAML Frontmatter 语法错误：{exc}"]
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        return {}, body, ["YAML Frontmatter 根节点必须是键值对映射。"]
    return loaded, body, errors


def _parse_custom_tools(raw_tools: Any, errors: list[str]) -> list[CustomToolSpec]:
    specs: list[CustomToolSpec] = []
    if not raw_tools:
        return specs
    if not isinstance(raw_tools, list):
        errors.append("custom_tools 必须是列表。")
        return specs
    seen_names: set[str] = set()
    for idx, item in enumerate(raw_tools):
        if not isinstance(item, dict):
            errors.append(f"custom_tools[{idx}] 必须是对象。")
            continue
        name = str(item.get("name") or "").strip()
        if not name or not re.match(r"^[a-zA-Z][a-zA-Z0-9_-]{1,63}$", name):
            errors.append(f"custom_tools[{idx}].name 格式不合法：{name!r}")
            continue
        if name in seen_names:
            errors.append(f"custom_tools 中存在重复工具名：{name}")
            continue
        seen_names.add(name)
        runtime = str(item.get("runtime") or "python").strip().lower()
        if runtime not in VALID_RUNTIMES:
            errors.append(f"工具 `{name}` 的 runtime `{runtime}` 不受支持（支持：{', '.join(sorted(VALID_RUNTIMES))}）。")
        entry = str(item.get("entry") or "").strip()
        if not entry or entry.startswith("/") or entry.startswith("\\") or ".." in Path(entry).parts:
            errors.append(f"工具 `{name}` 的 entry 必须是 Skill 目录内的安全相对路径：{entry!r}")
        params = item.get("parameters")
        if params is None:
            params = {"type": "object", "properties": {}}
        elif not isinstance(params, dict):
            errors.append(f"工具 `{name}` 的 parameters 必须是 JSON Schema 对象。")
            params = {"type": "object", "properties": {}}
        try:
            timeout_sec = max(2, min(int(item.get("timeout_sec") or item.get("timeoutSec") or 30), 120))
        except (TypeError, ValueError):
            timeout_sec = 30
        specs.append(
            CustomToolSpec(
                name=name,
                description=str(item.get("description") or f"自定义工具 {name}").strip(),
                runtime=runtime,
                entry=entry,
                parameters=params,
                timeout_sec=timeout_sec,
                risk_level="custom_script",
            )
        )
    return specs


def parse_skill_markdown(
    raw_markdown: str,
    *,
    source: str = "user",
    file_path: Path | None = None,
    skill_dir: Path | None = None,
    fallback_id: str | None = None,
) -> SkillDefinition:
    meta, body, errors = parse_frontmatter(raw_markdown)
    warnings: list[str] = []

    skill_id = str(meta.get("id") or fallback_id or "").strip().lower()
    if not skill_id:
        errors.append("缺少必填字段 `id`。")
    elif not SKILL_ID_RE.match(skill_id):
        errors.append(f"`id` 格式不合法（仅允许小写字母、数字和连字符，长度 2-49）：{skill_id}")

    name = str(meta.get("name") or skill_id or "未命名 Skill").strip()
    description = str(meta.get("description") or "").strip()
    if not description:
        warnings.append("建议填写 `description`，以便 Agent 在自然语言对话中按需发现并调用该 Skill。")

    version = str(meta.get("version") or "1.0.0").strip()
    author = str(meta.get("author") or ("builtin" if source == "builtin" else "user")).strip()

    raw_scopes = meta.get("scopes")
    if raw_scopes is None:
        scopes = ["paper", "topic", "library", "global"]
    elif isinstance(raw_scopes, list):
        scopes = [str(s).strip().lower() for s in raw_scopes if str(s).strip()]
        invalid_scopes = [s for s in scopes if s not in VALID_SCOPES]
        if invalid_scopes:
            errors.append(f"包含未知 scopes：{', '.join(invalid_scopes)}")
        scopes = [s for s in scopes if s in VALID_SCOPES] or ["global"]
    else:
        errors.append("`scopes` 必须是列表，例如 `[paper, library]`。")
        scopes = ["global"]

    requires_knowledge = bool(meta.get("requires_knowledge_mode") or meta.get("requiresKnowledgeMode") or False)

    slash_raw = meta.get("slash")
    slash: str | None = None
    if slash_raw is not None and str(slash_raw).strip():
        slash = str(slash_raw).strip()
        if not slash.startswith("/"):
            slash = f"/{slash}"
        if not SLASH_RE.match(slash):
            errors.append(f"`slash` 命令格式不合法（例如 `/audit`）：{slash}")

    quick_action = bool(meta.get("quick_action") if "quick_action" in meta else meta.get("quickAction", False))

    raw_groups = meta.get("tool_groups") if "tool_groups" in meta else meta.get("toolGroups")
    tool_groups: list[str] = []
    if isinstance(raw_groups, list):
        for g in raw_groups:
            gs = str(g).strip()
            if not gs:
                continue
            if gs not in KNOWN_TOOL_GROUPS:
                warnings.append(f"未知的内置工具组 `{gs}`，将被忽略。")
            else:
                tool_groups.append(gs)
    elif raw_groups is not None:
        errors.append("`tool_groups` 必须是列表。")

    if not requires_knowledge and any(g in KNOWLEDGE_ONLY_GROUPS for g in tool_groups):
        warnings.append("引用了知识库工具组但 `requires_knowledge_mode` 为 false；基础阅读模式下知识库工具会被自动跳过。")

    raw_allowed = meta.get("allowed_tools") if "allowed_tools" in meta else meta.get("allowedTools")
    allowed_tools = [str(t).strip() for t in raw_allowed if str(t).strip()] if isinstance(raw_allowed, list) else []

    try:
        max_steps = max(2, min(int(meta.get("max_steps") or meta.get("maxSteps") or 6), 12))
    except (TypeError, ValueError):
        max_steps = 6
        warnings.append("`max_steps` 不是有效整数，已回退为默认值 6。")

    raw_tier = str(meta.get("model_tier") or meta.get("modelTier") or "").strip().lower()
    model_tier: str | None = raw_tier if raw_tier in {"fast", "balanced", "reasoning"} else None
    if raw_tier and model_tier is None:
        warnings.append(f"未知的 `model_tier` 值 `{raw_tier}`（支持 fast / balanced / reasoning），已忽略。")

    raw_custom_tools = meta.get("custom_tools") if "custom_tools" in meta else meta.get("customTools")
    if not raw_custom_tools and skill_dir is not None:
        tools_json_path = skill_dir / "tools.json"
        if tools_json_path.is_file():
            try:
                loaded_tools = json.loads(tools_json_path.read_text(encoding="utf-8"))
                raw_custom_tools = loaded_tools.get("tools") if isinstance(loaded_tools, dict) else loaded_tools
            except Exception as exc:
                errors.append(f"读取 tools.json 失败：{exc}")

    custom_tools = _parse_custom_tools(raw_custom_tools, errors)

    if skill_dir is not None:
        for ct in custom_tools:
            resolved = is_safe_relative_entry(skill_dir, ct.entry)
            if resolved is None:
                errors.append(f"自定义工具 `{ct.name}` 的路径 `{ct.entry}` 越界或非法。")
            elif not resolved.is_file():
                errors.append(f"自定义工具 `{ct.name}` 的入口脚本不存在：{ct.entry}")

    if not body:
        errors.append("Skill 指令正文不能为空。")
    elif len(body) > 6_000:
        warnings.append(f"Skill 正文较长（{len(body)} 字符），可能会占用较多模型上下文窗口。")

    code_files, has_code, content_sha256 = compute_skill_code_fingerprint(skill_dir, custom_tools)

    return SkillDefinition(
        id=skill_id or "invalid-skill",
        name=name,
        description=description,
        body=body,
        version=version,
        author=author,
        scopes=scopes,
        requires_knowledge_mode=requires_knowledge,
        slash=slash,
        quick_action=quick_action,
        tool_groups=tool_groups,
        allowed_tools=allowed_tools,
        max_steps=max_steps,
        model_tier=model_tier,
        custom_tools=custom_tools,
        source=source,
        file_path=str(file_path) if file_path else None,
        skill_dir=str(skill_dir) if skill_dir else None,
        raw_markdown=raw_markdown,
        has_code=has_code,
        code_files=code_files,
        content_sha256=content_sha256,
        trust_status="untrusted" if has_code else "not_required",
        validation_errors=errors,
        validation_warnings=warnings,
    )


def compute_skill_code_fingerprint(
    skill_dir: Path | None,
    custom_tools: list[CustomToolSpec],
) -> tuple[list[str], bool, str | None]:
    """Compute a deterministic SHA-256 fingerprint across all code files and tool specs."""
    code_files_set: set[str] = set()
    if skill_dir is not None and skill_dir.is_dir():
        scripts_dir = skill_dir / "scripts"
        if scripts_dir.is_dir():
            for path in sorted(scripts_dir.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts and not path.name.startswith("."):
                    code_files_set.add(path.relative_to(skill_dir).as_posix())
        tools_json = skill_dir / "tools.json"
        if tools_json.is_file():
            code_files_set.add("tools.json")
        for ct in custom_tools:
            resolved = is_safe_relative_entry(skill_dir, ct.entry)
            if resolved and resolved.is_file():
                code_files_set.add(resolved.relative_to(skill_dir).as_posix())

    code_files = sorted(code_files_set)
    has_code = bool(custom_tools or code_files)
    if not has_code:
        return [], False, None

    hasher = hashlib.sha256()
    spec_payload = json.dumps([ct.to_api() for ct in custom_tools], ensure_ascii=False, sort_keys=True)
    hasher.update(b"custom_tools:")
    hasher.update(spec_payload.encode("utf-8"))
    if skill_dir is not None:
        for rel in code_files:
            resolved = is_safe_relative_entry(skill_dir, rel)
            hasher.update(f"\nfile:{rel}\n".encode("utf-8"))
            if resolved and resolved.is_file():
                hasher.update(resolved.read_bytes())
    return code_files, True, hasher.hexdigest()


def render_skill_markdown(skill: SkillDefinition) -> str:
    frontmatter: dict[str, Any] = {
        "id": skill.id,
        "name": skill.name,
        "description": skill.description,
        "version": skill.version,
        "author": skill.author,
        "scopes": list(skill.scopes),
        "requires_knowledge_mode": bool(skill.requires_knowledge_mode),
        "quick_action": bool(skill.quick_action),
        "tool_groups": list(skill.tool_groups),
        "max_steps": int(skill.max_steps),
    }
    if skill.slash:
        frontmatter["slash"] = skill.slash
    if skill.model_tier:
        frontmatter["model_tier"] = skill.model_tier
    if skill.allowed_tools:
        frontmatter["allowed_tools"] = list(skill.allowed_tools)
    if skill.custom_tools:
        frontmatter["custom_tools"] = [
            {
                "name": ct.name,
                "description": ct.description,
                "runtime": ct.runtime,
                "entry": ct.entry,
                "timeout_sec": ct.timeout_sec,
                "parameters": ct.parameters,
            }
            for ct in skill.custom_tools
        ]
    dumped = yaml.safe_dump(frontmatter, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{dumped}\n---\n\n{skill.body.strip()}\n"


def validate_skill_markdown(raw_markdown: str, skill_dir: Path | None = None) -> dict[str, Any]:
    parsed = parse_skill_markdown(raw_markdown, source="user", skill_dir=skill_dir)
    return {
        "ok": len(parsed.validation_errors) == 0,
        "errors": parsed.validation_errors,
        "warnings": parsed.validation_warnings,
        "skill": parsed.to_api(include_body=False),
    }
