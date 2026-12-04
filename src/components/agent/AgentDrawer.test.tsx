import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AgentActionProposal,
  AgentSession,
  AgentSkill,
  AgentSseEvent
} from "../../types";

const mockAgentApi = vi.hoisted(() => ({
  getSettings: vi.fn(),
  saveSettings: vi.fn(),
  listSessions: vi.fn(),
  createSession: vi.fn(),
  updateSession: vi.fn(),
  deleteSession: vi.fn(),
  getSessionMessages: vi.fn(),
  streamTurn: vi.fn(),
  confirmAction: vi.fn(),
  rejectAction: vi.fn(),
  listSkills: vi.fn(),
  createSkill: vi.fn(),
  updateSkill: vi.fn(),
  toggleSkill: vi.fn(),
  deleteSkill: vi.fn(),
  resetSkill: vi.fn(),
  validateSkill: vi.fn(),
  importSkill: vi.fn(),
  listSkillFiles: vi.fn(),
  trustSkill: vi.fn(),
  revokeSkillTrust: vi.fn(),
  reloadSkills: vi.fn(),
  exportSkillUrl: vi.fn((id: string) => `http://127.0.0.1:8765/agent/skills/${id}/export.md`),
  listSelectableModels: vi.fn()
}));

vi.mock("../../lib/agent-api", () => ({
  agentApi: mockAgentApi
}));

import { AgentDrawer } from "./AgentDrawer";

const paperSession: AgentSession = {
  id: "sess-paper-1",
  title: "精读：Attention Paper",
  scopeType: "paper",
  scopeId: 1,
  scopeLabel: "Attention Paper",
  approvalMode: "inherit",
  effectiveApprovalMode: "confirm",
  pinned: false,
  archived: false,
  messageCount: 0,
  pendingActionCount: 0,
  createdAt: "2026-12-03T00:00:00Z",
  updatedAt: "2026-12-03T00:00:00Z"
};

const builtinSkill: AgentSkill = {
  id: "paper-preread",
  name: "预读导览卡片",
  description: "快速梳理论文要点",
  version: "1.0.0",
  author: "builtin",
  scopes: ["paper"],
  requiresKnowledgeMode: false,
  slash: "/preread",
  quickAction: true,
  toolGroups: ["paper_read"],
  allowedTools: [],
  maxSteps: 5,
  customTools: [],
  source: "builtin",
  enabled: true,
  hasCode: false,
  codeFiles: [],
  trustStatus: "not_required",
  validationErrors: [],
  validationWarnings: [],
  rawMarkdown: "---\nid: paper-preread\nname: 预读导览卡片\n---\nbody"
};

const codeSkillUntrusted: AgentSkill = {
  id: "table-parser",
  name: "表格抽取脚本包",
  description: "含 Python 脚本抽取 PDF 表格",
  version: "1.0.0",
  author: "user",
  scopes: ["paper"],
  requiresKnowledgeMode: false,
  slash: "/tables",
  quickAction: true,
  toolGroups: ["paper_read"],
  allowedTools: [],
  maxSteps: 6,
  customTools: [
    {
      name: "extract_tables",
      description: "抽取表格",
      runtime: "python",
      entry: "scripts/extract.py",
      parameters: { type: "object", properties: {} },
      timeoutSec: 30,
      riskLevel: "custom_script"
    }
  ],
  source: "user",
  enabled: true,
  hasCode: true,
  codeFiles: ["scripts/extract.py"],
  contentSha256: "abcdef1234567890abcdef",
  trustStatus: "untrusted",
  validationErrors: [],
  validationWarnings: [],
  rawMarkdown: "---\nid: table-parser\nname: 表格抽取脚本包\n---\nbody"
};

beforeEach(() => {
  vi.clearAllMocks();
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
  mockAgentApi.getSettings.mockResolvedValue({
    approvalMode: "confirm",
    toolMode: "auto",
    maxSteps: 6,
    skillPythonPath: ""
  });
  mockAgentApi.saveSettings.mockImplementation(async (patch) => ({
    approvalMode: patch.approvalMode ?? "confirm",
    toolMode: "auto",
    maxSteps: 6,
    skillPythonPath: ""
  }));
  mockAgentApi.listSessions.mockResolvedValue({ items: [paperSession], total: 1 });
  mockAgentApi.getSessionMessages.mockResolvedValue({ session: paperSession, messages: [] });
  mockAgentApi.listSkills.mockResolvedValue({
    items: [builtinSkill, codeSkillUntrusted],
    total: 2,
    skillsDir: "/tmp/skills",
    knownToolGroups: ["paper_read"],
    disclaimer: "请自行审核脚本安全性，本软件不负责。",
    disclaimerVersion: "v1"
  });
  mockAgentApi.listSkillFiles.mockResolvedValue({
    skillId: "table-parser",
    hasCode: true,
    trustStatus: "untrusted",
    contentSha256: "abcdef1234567890abcdef",
    disclaimer: "请自行审核脚本安全性，本软件不负责。",
    disclaimerVersion: "v1",
    files: [{ path: "scripts/extract.py", size: 42, isCode: true, isText: true, content: "print('hello table')" }]
  });
  mockAgentApi.trustSkill.mockResolvedValue({ ...codeSkillUntrusted, trustStatus: "trusted" });
  mockAgentApi.updateSession.mockImplementation(async (_id, patch) => ({
    ...paperSession,
    approvalMode: patch.approvalMode ?? "confirm",
    effectiveApprovalMode: patch.approvalMode ?? "confirm",
    modelOverride: patch.modelOverride ?? paperSession.modelOverride ?? "auto"
  }));
  mockAgentApi.listSelectableModels.mockResolvedValue({
    routing: {
      defaultTier: "balanced",
      autoRoutingEnabled: true,
      slots: {
        fast: { providerId: "p-fast", model: "deepseek-chat" },
        balanced: { providerId: "p-fast", model: "deepseek-chat" },
        reasoning: { providerId: "p-fast", model: "deepseek-reasoner" }
      },
      fallbacks: []
    },
    providers: [
      {
        providerId: "p-fast",
        providerName: "DeepSeek",
        protocol: "openai_compatible",
        lastStatus: "ok",
        lastLatencyMs: 180,
        models: [
          { id: "deepseek-chat", label: "deepseek-chat", tiers: ["fast", "balanced"], enabled: true },
          { id: "deepseek-reasoner", label: "deepseek-reasoner", tiers: ["reasoning"], enabled: true }
        ]
      }
    ]
  });
});

describe("AgentDrawer & SkillManagerDialog", () => {
  it("streams tool calls, citations, action proposals, and supports approval mode switching", async () => {
    const user = userEvent.setup();
    const onCitationClick = vi.fn();
    const onActionApplied = vi.fn();
    const setMessage = vi.fn();

    const proposal: AgentActionProposal = {
      id: "prop-1",
      sessionId: paperSession.id,
      turnId: "t1",
      actionType: "edit_report_draft",
      title: "追加到阅读报告草稿",
      summary: "追加消融实验结论",
      payload: { paperId: 1, kind: "reading_report", mode: "append", content: "## 消融结论\n效果提升明显。" },
      executionMode: "confirmed",
      status: "pending",
      createdAt: "2026-12-03T00:00:00Z"
    };

    mockAgentApi.streamTurn.mockImplementation(async (_sid, _payload, onEvent: (e: AgentSseEvent) => void) => {
      onEvent({ event: "turn_start", data: { sessionId: paperSession.id, turnId: "t1", userMessageId: 1, assistantMessageId: 2, approvalMode: "confirm" } });
      onEvent({ event: "tool_call_start", data: { callId: "c1", toolName: "read_paper_pages", label: "按页读取正文", arguments: { start_page: 5 } } });
      onEvent({ event: "tool_call_end", data: { callId: "c1", toolName: "read_paper_pages", label: "按页读取正文", status: "success", summary: "读取第 5 页", durationMs: 12 } });
      onEvent({ event: "citation", data: { index: 1, paperId: 1, paperTitle: "Attention Paper", sourceType: "text", pageNumber: 5, snippet: "Ablation table" } });
      onEvent({ event: "action_proposal", data: proposal });
      onEvent({ event: "delta", data: { text: "第 5 页展示了消融实验结果。" } });
      onEvent({ event: "turn_done", data: { sessionId: paperSession.id, turnId: "t1", assistantMessageId: 2, status: "completed", model: "mock-model" } });
    });

    mockAgentApi.getSessionMessages
      .mockResolvedValueOnce({ session: paperSession, messages: [] })
      .mockResolvedValueOnce({
        session: { ...paperSession, messageCount: 2, pendingActionCount: 1 },
        messages: [
          {
            id: 1,
            sessionId: paperSession.id,
            turnId: "t1",
            role: "user",
            content: "第 5 页讲了什么？",
            citations: [],
            status: "completed",
            toolCalls: [],
            actions: [],
            createdAt: "2026-12-03T00:00:00Z"
          },
          {
            id: 2,
            sessionId: paperSession.id,
            turnId: "t1",
            role: "assistant",
            content: "第 5 页展示了消融实验结果。",
            citations: [{ index: 1, paperId: 1, paperTitle: "Attention Paper", sourceType: "text", pageNumber: 5 }],
            status: "completed",
            toolCalls: [{ callId: "c1", toolName: "read_paper_pages", label: "按页读取正文", arguments: {}, resultSummary: "读取第 5 页", status: "success", durationMs: 12 }],
            actions: [proposal],
            createdAt: "2026-12-03T00:00:00Z"
          }
        ]
      });

    mockAgentApi.confirmAction.mockResolvedValue({
      ...proposal,
      status: "applied",
      result: { summary: "已追加到阅读报告草稿", paperId: 1 }
    });

    render(
      <AgentDrawer
        open
        docked={false}
        width={460}
        knowledgeModeEnabled
        activeScope={{ scopeType: "paper", scopeId: 1, scopeLabel: "Attention Paper" }}
        liveReaderContext={{ paperId: 1, paperTitle: "Attention Paper", pageNumber: 5 }}
        askRequest={null}
        onClose={vi.fn()}
        onToggleDocked={vi.fn()}
        onResizeWidth={vi.fn()}
        onStreamingChange={vi.fn()}
        onPendingActionsChange={vi.fn()}
        onCitationClick={onCitationClick}
        onActionApplied={onActionApplied}
        setMessage={setMessage}
      />
    );

    // Wait for initial load
    await waitFor(() => expect(mockAgentApi.listSessions).toHaveBeenCalled());

    // Switch approval mode to full_auto
    const approvalSelect = screen.getByLabelText("执行审批模式");
    await user.selectOptions(approvalSelect, "full_auto");
    await waitFor(() => expect(mockAgentApi.saveSettings).toHaveBeenCalledWith({ approvalMode: "full_auto" }));

    // Send message
    const textarea = screen.getByPlaceholderText(/输入问题/);
    await user.type(textarea, "第 5 页讲了什么？{Enter}");

    expect(await screen.findByText("第 5 页展示了消融实验结果。")).toBeInTheDocument();
    expect(screen.getByText(/已执行 1 个工具步骤/)).toBeInTheDocument();

    // Click citation pill
    await user.click(screen.getByRole("button", { name: /Attention Paper · P5/ }));
    expect(onCitationClick).toHaveBeenCalledWith(expect.objectContaining({ paperId: 1, pageNumber: 5 }));

    // Confirm pending action card
    await user.click(screen.getByRole("button", { name: /确认执行/ }));
    await waitFor(() => expect(mockAgentApi.confirmAction).toHaveBeenCalledWith("prop-1"));
    expect(onActionApplied).toHaveBeenCalledWith(expect.objectContaining({ id: "prop-1", status: "applied" }));
  });

  it("enforces source code review and security disclaimer before trusting code-bearing skills", async () => {
    const user = userEvent.setup();
    render(
      <AgentDrawer
        open
        docked={false}
        width={460}
        knowledgeModeEnabled
        activeScope={{ scopeType: "paper", scopeId: 1, scopeLabel: "Attention Paper" }}
        liveReaderContext={null}
        askRequest={null}
        onClose={vi.fn()}
        onToggleDocked={vi.fn()}
        onResizeWidth={vi.fn()}
        onStreamingChange={vi.fn()}
        onPendingActionsChange={vi.fn()}
        onCitationClick={vi.fn()}
        onActionApplied={vi.fn()}
        setMessage={vi.fn()}
      />
    );

    await waitFor(() => expect(mockAgentApi.listSkills).toHaveBeenCalled());

    // Open Skill Manager
    await user.click(screen.getByRole("button", { name: "Skill 管理" }));
    await user.click(await screen.findByRole("button", { name: /表格抽取脚本包/ }));

    // Script source and disclaimer are visible
    expect(await screen.findByText(/print\('hello table'\)/)).toBeInTheDocument();
    expect(screen.getByText(/请自行审核脚本安全性，本软件不负责/)).toBeInTheDocument();

    // Trust button is disabled until user explicitly ticks the disclaimer checkbox
    const trustBtn = screen.getByRole("button", { name: /信任并允许调用/ });
    expect(trustBtn).toBeDisabled();

    await user.click(screen.getByRole("checkbox"));
    expect(trustBtn).toBeEnabled();

    await user.click(trustBtn);
    await waitFor(() => expect(mockAgentApi.trustSkill).toHaveBeenCalledWith("table-parser", true));
  });

  it("allows inline model switching, persists modelOverride, and displays model_selected fallback status", async () => {
    const user = userEvent.setup();
    const setMessage = vi.fn();

    mockAgentApi.streamTurn.mockImplementation(async (_sid, _payload, onEvent: (e: AgentSseEvent) => void) => {
      onEvent({
        event: "turn_start",
        data: { sessionId: paperSession.id, turnId: "t2", userMessageId: 10, assistantMessageId: 11, approvalMode: "confirm" }
      });
      onEvent({
        event: "model_selected",
        data: {
          providerId: "p-fast",
          providerName: "DeepSeek",
          model: "deepseek-reasoner",
          tier: "reasoning",
          reason: "主模型失败，已自动降级切换",
          isFallback: true
        }
      });
      onEvent({ event: "delta", data: { text: "已通过深度推理模型完成分析。" } });
      onEvent({
        event: "turn_done",
        data: { sessionId: paperSession.id, turnId: "t2", assistantMessageId: 11, status: "completed", model: "deepseek-reasoner" }
      });
    });

    mockAgentApi.getSessionMessages
      .mockResolvedValueOnce({ session: paperSession, messages: [] })
      .mockResolvedValueOnce({
        session: { ...paperSession, modelOverride: "provider:p-fast:deepseek-reasoner", messageCount: 2 },
        messages: [
          {
            id: 10,
            sessionId: paperSession.id,
            turnId: "t2",
            role: "user",
            content: "分析消融实验",
            citations: [],
            status: "completed",
            toolCalls: [],
            actions: [],
            createdAt: "2026-12-03T00:00:00Z"
          },
          {
            id: 11,
            sessionId: paperSession.id,
            turnId: "t2",
            role: "assistant",
            content: "已通过深度推理模型完成分析。",
            citations: [],
            status: "completed",
            toolCalls: [],
            actions: [],
            createdAt: "2026-12-03T00:00:00Z"
          }
        ]
      });

    render(
      <AgentDrawer
        open
        docked={false}
        width={460}
        knowledgeModeEnabled
        activeScope={{ scopeType: "paper", scopeId: 1, scopeLabel: "Attention Paper" }}
        liveReaderContext={{ paperId: 1, paperTitle: "Attention Paper", pageNumber: 3 }}
        askRequest={null}
        onClose={vi.fn()}
        onToggleDocked={vi.fn()}
        onResizeWidth={vi.fn()}
        onStreamingChange={vi.fn()}
        onPendingActionsChange={vi.fn()}
        onCitationClick={vi.fn()}
        onActionApplied={vi.fn()}
        setMessage={setMessage}
      />
    );

    await waitFor(() => expect(mockAgentApi.listSelectableModels).toHaveBeenCalled());

    const modelSelect = await screen.findByLabelText("选择模型");
    await user.selectOptions(modelSelect, "provider:p-fast:deepseek-reasoner");
    await waitFor(() =>
      expect(mockAgentApi.updateSession).toHaveBeenCalledWith(paperSession.id, {
        modelOverride: "provider:p-fast:deepseek-reasoner"
      })
    );

    const textarea = screen.getByPlaceholderText(/输入问题/);
    await user.type(textarea, "分析消融实验{Enter}");

    expect(await screen.findByText("已通过深度推理模型完成分析。")).toBeInTheDocument();
    expect(mockAgentApi.streamTurn).toHaveBeenCalledWith(
      paperSession.id,
      expect.objectContaining({
        modelSelection: "provider:p-fast:deepseek-reasoner"
      }),
      expect.any(Function),
      expect.any(AbortSignal)
    );
  });
});
