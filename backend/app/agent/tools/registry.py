from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from ..skills.schema import SkillDefinition


RiskLevel = Literal["read", "write", "custom_script"]


@dataclass
class ToolContext:
    session_id: str
    turn_id: str
    assistant_message_id: int | None
    scope_type: str
    scope_id: int | None
    knowledge_mode_enabled: bool
    approval_mode: str  # 'confirm' | 'auto_write' | 'full_auto'
    ephemeral_context: dict[str, Any] = field(default_factory=dict)
    active_skill: SkillDefinition | None = None
    skill_python_path: str = ""
    # Runtime callback to activate a skill mid-turn
    on_activate_skill: Callable[[SkillDefinition], None] | None = None
    # Optional live progress callback for long-running multi-step tools
    on_progress: Callable[[str, str], Awaitable[None]] | None = None
    # Optional direct SSE emitter for incremental table updates mid-tool
    on_sse_event: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None
    # Guard so on-demand local PDF parsing runs at most once per paper per turn
    auto_parsed_paper_ids: set[int] = field(default_factory=set)


@dataclass
class ToolResult:
    ok: bool = True
    summary: str = ""
    content: str = ""
    data: Any = None
    citations: list[dict[str, Any]] = field(default_factory=list)
    proposal: dict[str, Any] | None = None
    executed_action: dict[str, Any] | None = None
    activated_skill: dict[str, Any] | None = None
    papertables: list[dict[str, Any]] = field(default_factory=list)
    updated_papertables: list[dict[str, Any]] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


ToolHandler = Callable[[ToolContext, dict[str, Any]], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    group: str
    description: str
    parameters: dict[str, Any]
    scopes: tuple[str, ...]
    handler: ToolHandler
    requires_knowledge_mode: bool = False
    risk_level: RiskLevel = "read"
    default_for_scopes: tuple[str, ...] = ()
    label: str = ""

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all_specs(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def resolve(
        self,
        *,
        scope_type: str,
        knowledge_mode_enabled: bool,
        active_skill: SkillDefinition | None = None,
        extra_specs: list[ToolSpec] | None = None,
        max_tools: int = 10,
    ) -> list[ToolSpec]:
        selected: dict[str, ToolSpec] = {}

        # 1. Core default tools for this scope
        for spec in self._tools.values():
            if spec.requires_knowledge_mode and not knowledge_mode_enabled:
                continue
            if scope_type not in spec.scopes:
                continue
            if scope_type in spec.default_for_scopes:
                selected[spec.name] = spec

        # 2. Additional tools requested by active skill (tool_groups + allowed_tools)
        if active_skill is not None:
            requested_groups = set(active_skill.tool_groups)
            requested_names = set(active_skill.allowed_tools)
            for spec in self._tools.values():
                if spec.requires_knowledge_mode and not knowledge_mode_enabled:
                    continue
                if spec.group in requested_groups or spec.name in requested_names:
                    selected[spec.name] = spec

        # 3. Extra dynamic tools (e.g. trusted skill custom script tools)
        for spec in extra_specs or []:
            if spec.requires_knowledge_mode and not knowledge_mode_enabled:
                continue
            selected[spec.name] = spec

        ordered = list(selected.values())
        return ordered[:max_tools]


def build_default_registry() -> ToolRegistry:
    from .knowledge_tools import register_knowledge_tools
    from .paper_tools import register_paper_tools
    from .skill_tools import register_skill_tools
    from .write_tools import register_write_tools

    registry = ToolRegistry()
    register_paper_tools(registry)
    register_knowledge_tools(registry)
    register_write_tools(registry)
    register_skill_tools(registry)
    return registry
