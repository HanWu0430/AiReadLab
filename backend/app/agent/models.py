from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


ScopeType = Literal["paper", "topic", "library", "global"]
ApprovalMode = Literal["confirm", "auto_write", "full_auto"]
SessionApprovalMode = Literal["inherit", "confirm", "auto_write", "full_auto"]
AgentToolMode = Literal["auto", "native", "prompt"]
AgentThinkingMode = Literal["auto", "on", "off"]

VALID_SCOPES = {"paper", "topic", "library", "global"}
VALID_APPROVAL_MODES = {"confirm", "auto_write", "full_auto"}
VALID_SESSION_APPROVAL_MODES = {"inherit", "confirm", "auto_write", "full_auto"}
VALID_TOOL_MODES = {"auto", "native", "prompt"}

DISCLAIMER_VERSION = "v1"
SKILL_SECURITY_DISCLAIMER = (
    "安全提示与免责声明：该 Skill 包含可在您本机直接运行的代码或外部工具"
    "（具备访问本地文件与网络的能力）。请在启用前自行审核全部脚本源码的安全性。"
    "您选择信任并启用即表示自行承担相关风险，艾瑞德（AiReadLab）不对第三方或自定义 Skill "
    "代码的安全性及执行后果承担任何责任。"
)

DEFAULT_AGENT_SETTINGS: dict[str, Any] = {
    "approvalMode": "confirm",
    "toolMode": "auto",
    "maxSteps": 10,
    "skillPythonPath": "",
}


class AgentSettingsPayload(BaseModel):
    approvalMode: ApprovalMode | None = None
    toolMode: AgentToolMode | None = None
    maxSteps: int | None = None
    skillPythonPath: str | None = None


class CreateSessionPayload(BaseModel):
    title: str | None = None
    scopeType: ScopeType = "global"
    scopeId: int | None = None
    pinnedSkillId: str | None = None
    approvalMode: SessionApprovalMode = "inherit"
    modelOverride: str = "auto"


class UpdateSessionPayload(BaseModel):
    title: str | None = None
    pinnedSkillId: str | None = None
    clearPinnedSkill: bool = False
    approvalMode: SessionApprovalMode | None = None
    modelOverride: str | None = None
    pinned: bool | None = None
    archived: bool | None = None
    scopeType: ScopeType | None = None
    scopeId: int | None = None


class EphemeralContextPayload(BaseModel):
    paperId: int | None = None
    fileId: int | None = None
    pageNumber: int | None = None
    selectedText: str | None = None
    topicId: int | None = None
    collectionFilter: str | None = None
    tagFilter: str | None = None
    libraryQuery: str | None = None
    activeReportKind: str | None = None
    activeReportDraftPreview: str | None = None
    activeTab: str | None = None
    activePapertableId: str | None = None


class AgentTurnPayload(BaseModel):
    input: str
    skillId: str | None = None
    approvalMode: SessionApprovalMode | None = None
    modelSelection: str | None = None
    thinkingMode: AgentThinkingMode | None = None
    ephemeralContext: EphemeralContextPayload = Field(default_factory=EphemeralContextPayload)


class ProviderSavePayload(BaseModel):
    id: str | None = None
    name: str | None = None
    preset: str | None = None
    protocol: Literal["openai_compatible", "ollama"] | None = None
    baseUrl: str | None = None
    apiKey: str | None = None
    clearApiKey: bool = False
    apiMode: Literal["chat_completions", "responses"] | None = None
    apiPath: str | None = None
    authHeaderName: str | None = None
    authHeaderPrefix: str | None = None
    extraHeaders: str | None = None
    extraBody: str | None = None
    defaultModel: str | None = None
    models: list[Any] | None = None
    enabled: bool | None = None
    sortOrder: int | None = None


class ProviderTestPayload(BaseModel):
    model: str | None = None


class RoutingSavePayload(BaseModel):
    defaultTier: Literal["fast", "balanced", "reasoning"] | None = None
    autoRoutingEnabled: bool | None = None
    slots: dict[str, dict[str, str]] | None = None
    translation: dict[str, str] | None = None
    fallbacks: list[dict[str, str]] | None = None


class ProviderImportPayload(BaseModel):
    providers: list[ProviderSavePayload] = Field(default_factory=list)
    routing: RoutingSavePayload | None = None
    embedding: dict[str, Any] | None = None
    reranker: dict[str, Any] | None = None
    defaultLanguage: str | None = None


class SkillSavePayload(BaseModel):
    rawMarkdown: str | None = None
    id: str | None = None
    name: str | None = None
    description: str | None = None
    version: str | None = None
    author: str | None = None
    scopes: list[str] | None = None
    requiresKnowledgeMode: bool | None = None
    slash: str | None = None
    quickAction: bool | None = None
    toolGroups: list[str] | None = None
    allowedTools: list[str] | None = None
    maxSteps: int | None = None
    body: str | None = None
    enabled: bool | None = None


class SkillValidatePayload(BaseModel):
    rawMarkdown: str | None = None
    skillId: str | None = None


class SkillTogglePayload(BaseModel):
    enabled: bool


class SkillTrustPayload(BaseModel):
    acceptedDisclaimer: bool = False
    disclaimerVersion: str = DISCLAIMER_VERSION


class PapertableUpdatePayload(BaseModel):
    name: str | None = None
    title: str | None = None


class PapertableImportRowPayload(BaseModel):
    downloadPdf: bool = False
    buildKnowledge: bool = True


class PapertableBatchImportPayload(BaseModel):
    rowIds: list[str] = Field(default_factory=list)
    downloadPdf: bool = False
    buildKnowledge: bool = True


class PapertableColumnSpecPayload(BaseModel):
    key: str | None = None
    label: str
    description: str | None = None


class PapertableAddColumnsPayload(BaseModel):
    columns: list[PapertableColumnSpecPayload] = Field(default_factory=list)
    overwrite: bool = False


class PapertableFilterPayload(BaseModel):
    minScore: int | None = None
    maxScore: int | None = None
    relevanceTags: list[str] | None = None
    sources: list[str] | None = None
    docTypes: list[str] | None = None
    yearFrom: int | None = None
    yearTo: int | None = None
    requirePdf: bool | None = None
    requireOpenAccess: bool | None = None
    requireInLibrary: bool | None = None
    includeKeywords: list[str] | None = None
    excludeKeywords: list[str] | None = None
    keepRowIds: list[str] | None = None
    removeRowIds: list[str] | None = None
    sortBy: Literal["score-desc", "year-desc", "citations-desc"] | None = None
    limit: int | None = None
    saveAsNewTable: bool = False
    newTableName: str | None = None
