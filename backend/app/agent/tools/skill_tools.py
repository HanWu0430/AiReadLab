from __future__ import annotations

from typing import Any

from ...database import connect
from ..skills.manager import get_skill
from .registry import ToolContext, ToolRegistry, ToolResult, ToolSpec


async def _handle_activate_skill(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    skill_id = str(args.get("skill_id") or "").strip().lower()
    if not skill_id:
        return ToolResult(ok=False, summary="缺少 skill_id", content="请提供要激活的 skill_id。")

    with connect() as conn:
        skill = get_skill(conn, skill_id)

    if not skill:
        return ToolResult(ok=False, summary=f"未找到 Skill `{skill_id}`", content=f"未找到名为 `{skill_id}` 的 Skill。")
    if not skill.enabled:
        return ToolResult(ok=False, summary=f"Skill `{skill.name}` 已禁用", content=f"Skill `{skill.id}` 已被用户禁用。")
    if skill.validation_errors:
        return ToolResult(ok=False, summary=f"Skill `{skill.id}` 存在配置错误", content="；".join(skill.validation_errors))
    if skill.requires_knowledge_mode and not ctx.knowledge_mode_enabled:
        return ToolResult(
            ok=False,
            summary=f"Skill `{skill.name}` 需要知识库模式",
            content=f"Skill `{skill.name}` 依赖知识库研究模式，当前处于基础阅读模式无法启用。",
        )
    if skill.has_code and skill.trust_status != "trusted":
        return ToolResult(
            ok=False,
            summary=f"Skill `{skill.name}` 含脚本且尚未信任",
            content=f"Skill `{skill.name}` 包含自定义可执行脚本，需要用户先在 Skill 管理中审核源码并信任后方可使用。",
        )

    if ctx.on_activate_skill is not None:
        ctx.on_activate_skill(skill)

    extra_tools_note = ""
    if skill.tool_groups or skill.custom_tools:
        names = list(skill.tool_groups) + [ct.name for ct in skill.custom_tools]
        extra_tools_note = f"\n\n[已为本轮后续步骤解锁工具组/自定义工具：{', '.join(names)}]"

    return ToolResult(
        ok=True,
        summary=f"已激活 Skill：{skill.name}",
        content=f"## 已激活 Skill：{skill.name} (`{skill.id}`)\n\n{skill.body}{extra_tools_note}",
        activated_skill={"id": skill.id, "name": skill.name, "slash": skill.slash},
    )


def register_skill_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="activate_skill",
            group="meta",
            label="按需加载 Skill",
            description="当用户需求匹配某个专业研究 Skill（如预读导览、精读拆解、阅读报告编写、跨论文对比、文献调研或自定义 Skill）时，调用此工具加载该 Skill 的详细操作指南并解锁其专属工具。",
            parameters={
                "type": "object",
                "properties": {
                    "skill_id": {"type": "string", "description": "要激活的 Skill ID。"},
                },
                "required": ["skill_id"],
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("paper", "topic", "library", "global"),
            handler=_handle_activate_skill,
        )
    )
