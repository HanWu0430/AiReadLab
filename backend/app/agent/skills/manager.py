from __future__ import annotations

import io
import shutil
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from ...database import get_setting, get_skills_dir, json_dump, json_load, now_iso, upsert_setting
from ..models import DISCLAIMER_VERSION, SKILL_SECURITY_DISCLAIMER
from .builtin import load_builtin_skills
from .schema import (
    SKILL_ID_RE,
    SkillDefinition,
    is_safe_relative_entry,
    parse_skill_markdown,
    render_skill_markdown,
    validate_skill_markdown,
)


def _get_skills_config(conn: sqlite3.Connection) -> dict[str, Any]:
    saved = get_setting(conn, "agent_skills_config", {})
    return saved if isinstance(saved, dict) else {}


def _set_skill_enabled_config(conn: sqlite3.Connection, skill_id: str, enabled: bool) -> None:
    config = _get_skills_config(conn)
    disabled_list = set(config.get("disabled") or [])
    if enabled:
        disabled_list.discard(skill_id)
    else:
        disabled_list.add(skill_id)
    config["disabled"] = sorted(disabled_list)
    upsert_setting(conn, "agent_skills_config", config)


def _trust_map(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute("SELECT * FROM agent_skill_trust").fetchall()
    return {
        str(row["skill_id"]): {
            "contentSha256": row["content_sha256"],
            "fileManifest": json_load(row["file_manifest_json"], []),
            "disclaimerVersion": row["disclaimer_version"],
            "trustedAt": row["trusted_at"],
        }
        for row in rows
    }


def _apply_trust_state(skill: SkillDefinition, trust_records: dict[str, dict[str, Any]]) -> None:
    if not skill.has_code:
        skill.trust_status = "not_required"
        skill.trusted_at = None
        return
    record = trust_records.get(skill.id)
    if not record:
        skill.trust_status = "untrusted"
        skill.trusted_at = None
        return
    if record.get("contentSha256") == skill.content_sha256:
        skill.trust_status = "trusted"
        skill.trusted_at = record.get("trustedAt")
    else:
        skill.trust_status = "modified"
        skill.trusted_at = record.get("trustedAt")


def _discover_user_skill_files(skills_root: Path) -> list[tuple[Path, Path | None, str]]:
    """Return list of (skill_md_path, skill_dir_or_none, fallback_id)."""
    found: list[tuple[Path, Path | None, str]] = []
    if not skills_root.is_dir():
        return found
    for entry in sorted(skills_root.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_file() and entry.suffix.lower() == ".md":
            found.append((entry, None, entry.stem.lower()))
        elif entry.is_dir():
            skill_md = entry / "SKILL.md"
            if skill_md.is_file():
                found.append((skill_md, entry, entry.name.lower()))
    return found


def load_all_skills(conn: sqlite3.Connection) -> list[SkillDefinition]:
    builtins = {s.id: s for s in load_builtin_skills()}
    merged: dict[str, SkillDefinition] = dict(builtins)

    skills_root = get_skills_dir()
    for md_path, skill_dir, fallback_id in _discover_user_skill_files(skills_root):
        try:
            raw = md_path.read_text(encoding="utf-8")
        except Exception:
            continue
        source_label = "user_override" if fallback_id in builtins else "user"
        parsed = parse_skill_markdown(
            raw,
            source=source_label,
            file_path=md_path,
            skill_dir=skill_dir,
            fallback_id=fallback_id,
        )
        if parsed.id in builtins:
            parsed.source = "user_override"
        merged[parsed.id] = parsed

    config = _get_skills_config(conn)
    disabled_ids = set(config.get("disabled") or [])
    trust_records = _trust_map(conn)

    result: list[SkillDefinition] = []
    for skill in merged.values():
        skill.enabled = skill.id not in disabled_ids
        _apply_trust_state(skill, trust_records)
        result.append(skill)

    # Built-ins first in stable order, then user skills alphabetically
    builtin_order = {sid: idx for idx, sid in enumerate(builtins.keys())}
    result.sort(key=lambda s: (0 if s.id in builtin_order else 1, builtin_order.get(s.id, 999), s.id))
    return result


def get_skill(conn: sqlite3.Connection, skill_id: str) -> SkillDefinition | None:
    for skill in load_all_skills(conn):
        if skill.id == skill_id:
            return skill
    return None


def list_eligible_skills(
    conn: sqlite3.Connection,
    *,
    scope_type: str,
    knowledge_mode_enabled: bool,
) -> list[SkillDefinition]:
    eligible: list[SkillDefinition] = []
    for skill in load_all_skills(conn):
        if not skill.enabled:
            continue
        if skill.validation_errors:
            continue
        if skill.requires_knowledge_mode and not knowledge_mode_enabled:
            continue
        if scope_type not in skill.scopes:
            continue
        if skill.has_code and skill.trust_status != "trusted":
            continue
        eligible.append(skill)
    return eligible


def _build_markdown_from_payload(payload: dict[str, Any], existing: SkillDefinition | None = None) -> str:
    if payload.get("rawMarkdown"):
        return str(payload["rawMarkdown"])
    skill_id = str(payload.get("id") or (existing.id if existing else "")).strip().lower()
    skill = SkillDefinition(
        id=skill_id,
        name=str(payload.get("name") or (existing.name if existing else skill_id)).strip(),
        description=str(payload.get("description") if payload.get("description") is not None else (existing.description if existing else "")).strip(),
        body=str(payload.get("body") if payload.get("body") is not None else (existing.body if existing else "")).strip(),
        version=str(payload.get("version") or (existing.version if existing else "1.0.0")).strip(),
        author=str(payload.get("author") or (existing.author if existing else "user")).strip(),
        scopes=list(payload["scopes"]) if payload.get("scopes") is not None else (list(existing.scopes) if existing else ["paper"]),
        requires_knowledge_mode=bool(
            payload["requiresKnowledgeMode"]
            if payload.get("requiresKnowledgeMode") is not None
            else (existing.requires_knowledge_mode if existing else False)
        ),
        slash=payload.get("slash") if "slash" in payload and payload.get("slash") is not None else (existing.slash if existing else None),
        quick_action=bool(
            payload["quickAction"]
            if payload.get("quickAction") is not None
            else (existing.quick_action if existing else False)
        ),
        tool_groups=list(payload["toolGroups"]) if payload.get("toolGroups") is not None else (list(existing.tool_groups) if existing else ["paper_read"]),
        allowed_tools=list(payload["allowedTools"]) if payload.get("allowedTools") is not None else (list(existing.allowed_tools) if existing else []),
        max_steps=int(payload["maxSteps"]) if payload.get("maxSteps") is not None else (existing.max_steps if existing else 6),
        custom_tools=list(existing.custom_tools) if existing else [],
    )
    return render_skill_markdown(skill)


def save_skill(conn: sqlite3.Connection, payload: dict[str, Any], target_skill_id: str | None = None) -> SkillDefinition:
    existing = get_skill(conn, target_skill_id) if target_skill_id else None
    raw_markdown = _build_markdown_from_payload(payload, existing=existing)

    # Determine directory if updating an existing directory skill
    existing_dir = Path(existing.skill_dir) if existing and existing.skill_dir else None
    parsed = parse_skill_markdown(raw_markdown, source="user", skill_dir=existing_dir, fallback_id=target_skill_id)
    if parsed.validation_errors:
        raise HTTPException(status_code=400, detail="Skill 校验失败：" + "；".join(parsed.validation_errors))
    if target_skill_id and parsed.id != target_skill_id:
        raise HTTPException(status_code=400, detail=f"Skill ID 不允许在更新时更改（期望 {target_skill_id}，实际 {parsed.id}）。")

    skills_root = get_skills_dir()
    skill_dir = existing_dir or (skills_root / parsed.id)
    skill_dir.mkdir(parents=True, exist_ok=True)
    md_path = skill_dir / "SKILL.md"
    md_path.write_text(raw_markdown.strip() + "\n", encoding="utf-8")

    # Remove legacy flat file if we migrated to directory form
    flat_file = skills_root / f"{parsed.id}.md"
    if flat_file.is_file():
        flat_file.unlink()

    if payload.get("enabled") is not None:
        _set_skill_enabled_config(conn, parsed.id, bool(payload["enabled"]))

    saved = get_skill(conn, parsed.id)
    assert saved is not None
    return saved


def toggle_skill(conn: sqlite3.Connection, skill_id: str, enabled: bool) -> SkillDefinition:
    skill = get_skill(conn, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill 不存在：{skill_id}")
    _set_skill_enabled_config(conn, skill_id, enabled)
    updated = get_skill(conn, skill_id)
    assert updated is not None
    return updated


def delete_skill(conn: sqlite3.Connection, skill_id: str) -> dict[str, Any]:
    skill = get_skill(conn, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill 不存在：{skill_id}")
    if skill.source == "builtin":
        raise HTTPException(status_code=400, detail="内置 Skill 不可删除，但你可以禁用它或覆盖定制。")
    skills_root = get_skills_dir()
    dir_path = skills_root / skill_id
    flat_path = skills_root / f"{skill_id}.md"
    if dir_path.is_dir():
        shutil.rmtree(dir_path)
    if flat_path.is_file():
        flat_path.unlink()
    conn.execute("DELETE FROM agent_skill_trust WHERE skill_id = ?", (skill_id,))
    return {"deleted": True, "id": skill_id}


def reset_builtin_skill(conn: sqlite3.Connection, skill_id: str) -> SkillDefinition:
    builtins = {s.id for s in load_builtin_skills()}
    if skill_id not in builtins:
        raise HTTPException(status_code=400, detail=f"`{skill_id}` 不是内置 Skill，无法恢复默认。")
    skills_root = get_skills_dir()
    dir_path = skills_root / skill_id
    flat_path = skills_root / f"{skill_id}.md"
    if dir_path.is_dir():
        shutil.rmtree(dir_path)
    if flat_path.is_file():
        flat_path.unlink()
    conn.execute("DELETE FROM agent_skill_trust WHERE skill_id = ?", (skill_id,))
    _set_skill_enabled_config(conn, skill_id, True)
    restored = get_skill(conn, skill_id)
    assert restored is not None
    return restored


def list_skill_files(conn: sqlite3.Connection, skill_id: str) -> dict[str, Any]:
    skill = get_skill(conn, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill 不存在：{skill_id}")
    files: list[dict[str, Any]] = []
    if skill.skill_dir and Path(skill.skill_dir).is_dir():
        root = Path(skill.skill_dir)
        for path in sorted(root.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.name.startswith("."):
                continue
            rel = path.relative_to(root).as_posix()
            size = path.stat().st_size
            try:
                content = path.read_text(encoding="utf-8")[:60_000]
                is_text = True
            except UnicodeDecodeError:
                content = "[二进制文件，无法文本预览]"
                is_text = False
            files.append(
                {
                    "path": rel,
                    "size": size,
                    "isCode": rel in skill.code_files,
                    "isText": is_text,
                    "content": content,
                }
            )
    else:
        files.append(
            {
                "path": "SKILL.md",
                "size": len((skill.raw_markdown or "").encode("utf-8")),
                "isCode": False,
                "isText": True,
                "content": skill.raw_markdown or render_skill_markdown(skill),
            }
        )
    return {
        "skillId": skill.id,
        "hasCode": skill.has_code,
        "trustStatus": skill.trust_status,
        "contentSha256": skill.content_sha256,
        "disclaimer": SKILL_SECURITY_DISCLAIMER,
        "disclaimerVersion": DISCLAIMER_VERSION,
        "files": files,
    }


def trust_skill(conn: sqlite3.Connection, skill_id: str, accepted_disclaimer: bool, disclaimer_version: str) -> SkillDefinition:
    if not accepted_disclaimer:
        raise HTTPException(status_code=400, detail="请先阅读并勾选同意安全免责声明后再信任该 Skill。")
    skill = get_skill(conn, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill 不存在：{skill_id}")
    if not skill.has_code or not skill.content_sha256:
        return skill
    if skill.validation_errors:
        raise HTTPException(status_code=400, detail="该 Skill 存在校验错误，请修复后再信任：" + "；".join(skill.validation_errors))
    now = now_iso()
    conn.execute(
        """
        INSERT INTO agent_skill_trust(skill_id, content_sha256, file_manifest_json, disclaimer_version, trusted_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(skill_id) DO UPDATE SET
            content_sha256 = excluded.content_sha256,
            file_manifest_json = excluded.file_manifest_json,
            disclaimer_version = excluded.disclaimer_version,
            trusted_at = excluded.trusted_at
        """,
        (skill.id, skill.content_sha256, json_dump(skill.code_files), disclaimer_version or DISCLAIMER_VERSION, now),
    )
    updated = get_skill(conn, skill.id)
    assert updated is not None
    return updated


def revoke_skill_trust(conn: sqlite3.Connection, skill_id: str) -> SkillDefinition:
    skill = get_skill(conn, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill 不存在：{skill_id}")
    conn.execute("DELETE FROM agent_skill_trust WHERE skill_id = ?", (skill_id,))
    updated = get_skill(conn, skill_id)
    assert updated is not None
    return updated


def import_skill_upload(conn: sqlite3.Connection, filename: str, raw_bytes: bytes) -> SkillDefinition:
    lower_name = (filename or "").lower()
    if lower_name.endswith(".md"):
        try:
            content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="SKILL.md 必须是 UTF-8 编码文本。") from exc
        fallback_id = Path(filename).stem.lower()
        parsed = parse_skill_markdown(content, source="user", fallback_id=fallback_id)
        if parsed.validation_errors:
            raise HTTPException(status_code=400, detail="导入的 Markdown Skill 校验失败：" + "；".join(parsed.validation_errors))
        return save_skill(conn, {"rawMarkdown": content})

    if lower_name.endswith(".zip"):
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
        except zipfile.BadZipFile as exc:
            raise HTTPException(status_code=400, detail="上传文件不是有效的 ZIP 压缩包。") from exc

        with zf:
            names = [info.filename for info in zf.infolist() if not info.is_dir() and not info.filename.startswith("__MACOSX/")]
            if not names:
                raise HTTPException(status_code=400, detail="ZIP 包为空。")

            # Strip single common top-level directory if present
            top_parts = {Path(n).parts[0] for n in names if Path(n).parts}
            strip_prefix = ""
            if len(top_parts) == 1 and all(len(Path(n).parts) > 1 for n in names):
                strip_prefix = f"{next(iter(top_parts))}/"

            rel_files: dict[str, bytes] = {}
            for info in zf.infolist():
                if info.is_dir() or info.filename.startswith("__MACOSX/"):
                    continue
                rel = info.filename[len(strip_prefix) :] if strip_prefix and info.filename.startswith(strip_prefix) else info.filename
                rel = rel.lstrip("/")
                if not rel or ".." in Path(rel).parts or Path(rel).is_absolute():
                    raise HTTPException(status_code=400, detail=f"ZIP 包包含非法路径：{info.filename}")
                if info.file_size > 5 * 1024 * 1024:
                    raise HTTPException(status_code=400, detail=f"ZIP 包内单个文件超过 5MB 上限：{rel}")
                rel_files[rel] = zf.read(info)

            if "SKILL.md" not in rel_files:
                raise HTTPException(status_code=400, detail="Skill ZIP 包根目录（或单层子目录）下必须包含 SKILL.md。")

            try:
                skill_md_text = rel_files["SKILL.md"].decode("utf-8")
            except UnicodeDecodeError as exc:
                raise HTTPException(status_code=400, detail="ZIP 包中的 SKILL.md 必须是 UTF-8 文本。") from exc

            fallback_id = Path(filename).stem.lower()
            prelim = parse_skill_markdown(skill_md_text, source="user", fallback_id=fallback_id)
            if not SKILL_ID_RE.match(prelim.id):
                raise HTTPException(status_code=400, detail=f"Skill ID 格式不合法：{prelim.id}")

            skills_root = get_skills_dir()
            target_dir = skills_root / prelim.id
            if target_dir.exists():
                shutil.rmtree(target_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            for rel, data in rel_files.items():
                dest = is_safe_relative_entry(target_dir, rel)
                if dest is None:
                    shutil.rmtree(target_dir, ignore_errors=True)
                    raise HTTPException(status_code=400, detail=f"非法目标路径：{rel}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)

            # Force re-audit when importing/updating a code-bearing package
            conn.execute("DELETE FROM agent_skill_trust WHERE skill_id = ?", (prelim.id,))
            imported = get_skill(conn, prelim.id)
            assert imported is not None
            return imported

    raise HTTPException(status_code=400, detail="仅支持导入 .md 文件或 .zip Skill 包。")
