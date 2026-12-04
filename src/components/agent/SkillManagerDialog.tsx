import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileCode2,
  FolderSync,
  Plus,
  RotateCcw,
  Save,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Upload,
  X
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { agentApi } from "../../lib/agent-api";
import type {
  AgentSkill,
  AgentSkillFilesResult,
  AgentSkillValidationResult
} from "../../types";

type SkillManagerDialogProps = {
  onClose: () => void;
  onSkillsChanged: () => void;
  setMessage: (msg: string) => void;
};

const NEW_SKILL_TEMPLATE = `---
id: my-custom-skill
name: 我的自定义科研 Skill
description: 用一句话说明该 Skill 适合什么场景，方便助手按需调用。
version: 1.0.0
author: user
scopes: [paper]
requires_knowledge_mode: false
slash: /custom
quick_action: true
tool_groups: [paper_read, annotations_read]
max_steps: 6
---

# 角色与目标
你是一名专业学术研究助手。

# 执行步骤
1. 先调用 \`get_paper_outline\` 了解论文结构。
2. 按需调用 \`read_paper_pages\` 读取关键章节正文，不要凭空猜测。

# 输出要求
使用中文 Markdown 输出，重要结论后标注原文页码。
`;

export function SkillManagerDialog({
  onClose,
  onSkillsChanged,
  setMessage
}: SkillManagerDialogProps) {
  const [skills, setSkills] = useState<AgentSkill[]>([]);
  const [skillsDir, setSkillsDir] = useState("");
  const [disclaimer, setDisclaimer] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [draftMarkdown, setDraftMarkdown] = useState("");
  const [validation, setValidation] = useState<AgentSkillValidationResult | null>(null);
  const [filesInfo, setFilesInfo] = useState<AgentSkillFilesResult | null>(null);
  const [activeCodeFilePath, setActiveCodeFilePath] = useState<string>("");
  const [disclaimerAccepted, setDisclaimerAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [localError, setLocalError] = useState("");
  const importInputRef = useRef<HTMLInputElement>(null);

  const selectedSkill = creating ? null : skills.find((s) => s.id === selectedId) ?? null;

  async function loadSkills(keepId?: string | null) {
    setBusy(true);
    setLocalError("");
    try {
      const res = await agentApi.listSkills({ includeDisabled: true });
      setSkills(res.items);
      setSkillsDir(res.skillsDir);
      setDisclaimer(res.disclaimer);
      const nextId = keepId !== undefined ? keepId : selectedId ?? res.items[0]?.id ?? null;
      if (nextId && res.items.some((s) => s.id === nextId)) {
        selectSkillItem(res.items.find((s) => s.id === nextId)!);
      } else if (res.items[0]) {
        selectSkillItem(res.items[0]);
      }
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  function selectSkillItem(skill: AgentSkill) {
    setCreating(false);
    setSelectedId(skill.id);
    setDraftMarkdown(skill.rawMarkdown || "");
    setValidation(null);
    setDisclaimerAccepted(false);
    setFilesInfo(null);
    setActiveCodeFilePath("");
    if (skill.hasCode) {
      void agentApi
        .listSkillFiles(skill.id)
        .then((res) => {
          setFilesInfo(res);
          const firstCode = res.files.find((f) => f.isCode) ?? res.files[0];
          setActiveCodeFilePath(firstCode?.path || "");
        })
        .catch(() => {
          setFilesInfo(null);
        });
    }
  }

  useEffect(() => {
    void loadSkills();
  }, []);

  async function handleValidate() {
    setLocalError("");
    try {
      const res = await agentApi.validateSkill(draftMarkdown);
      setValidation(res);
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    }
  }

  async function handleSave() {
    setBusy(true);
    setLocalError("");
    try {
      const saved = creating
        ? await agentApi.createSkill({ rawMarkdown: draftMarkdown })
        : await agentApi.updateSkill(selectedSkill!.id, { rawMarkdown: draftMarkdown });
      setMessage(`已保存 Skill：${saved.name}`);
      onSkillsChanged();
      await loadSkills(saved.id);
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleToggle(skill: AgentSkill) {
    setBusy(true);
    setLocalError("");
    try {
      const updated = await agentApi.toggleSkill(skill.id, !skill.enabled);
      setMessage(`${updated.enabled ? "已启用" : "已禁用"} Skill：${updated.name}`);
      onSkillsChanged();
      await loadSkills(updated.id);
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleReset(skill: AgentSkill) {
    setBusy(true);
    setLocalError("");
    try {
      const restored = await agentApi.resetSkill(skill.id);
      setMessage(`已恢复内置 Skill 默认内容：${restored.name}`);
      onSkillsChanged();
      await loadSkills(restored.id);
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(skill: AgentSkill) {
    setBusy(true);
    setLocalError("");
    try {
      await agentApi.deleteSkill(skill.id);
      setMessage(`已删除自定义 Skill：${skill.name}`);
      onSkillsChanged();
      await loadSkills(null);
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleImport(file: File) {
    setBusy(true);
    setLocalError("");
    try {
      const imported = await agentApi.importSkill(file);
      onSkillsChanged();
      await loadSkills(imported.id);
      setMessage(
        imported.hasCode
          ? `已导入含脚本的 Skill 包「${imported.name}」：请先审核脚本源码并签署免责声明后启用。`
          : `已导入 Skill「${imported.name}」`
      );
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleTrust(skill: AgentSkill) {
    setBusy(true);
    setLocalError("");
    try {
      const trusted = await agentApi.trustSkill(skill.id, disclaimerAccepted);
      setMessage(`已审核并信任 Skill「${trusted.name}」`);
      onSkillsChanged();
      await loadSkills(trusted.id);
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleRevokeTrust(skill: AgentSkill) {
    setBusy(true);
    setLocalError("");
    try {
      const updated = await agentApi.revokeSkillTrust(skill.id);
      setMessage(`已撤销对 Skill「${updated.name}」的信任`);
      onSkillsChanged();
      await loadSkills(updated.id);
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleReload() {
    setBusy(true);
    setLocalError("");
    try {
      await agentApi.reloadSkills();
      onSkillsChanged();
      await loadSkills(selectedId);
      setMessage("已重新扫描本地 Skill 目录。");
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  const activeFileObj = filesInfo?.files.find((f) => f.path === activeCodeFilePath) ?? filesInfo?.files[0];

  return (
    <div className="agent-modal-backdrop" role="dialog" aria-modal="true" aria-label="Skill 管理">
      <div className="agent-skill-modal">
        <header className="agent-skill-modal-header">
          <div>
            <h2>Skill 扩展管理</h2>
            <small>本地目录：{skillsDir || "<data_dir>/skills"}</small>
          </div>
          <div className="agent-skill-modal-actions">
            <input
              ref={importInputRef}
              type="file"
              accept=".md,.zip"
              hidden
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void handleImport(file);
                e.target.value = "";
              }}
            />
            <button type="button" onClick={() => importInputRef.current?.click()} disabled={busy}>
              <Upload size={14} />
              导入 .md / .zip
            </button>
            <button type="button" onClick={() => void handleReload()} disabled={busy}>
              <FolderSync size={14} />
              刷新目录
            </button>
            <button
              type="button"
              className="primary-action"
              onClick={() => {
                setCreating(true);
                setSelectedId(null);
                setDraftMarkdown(NEW_SKILL_TEMPLATE);
                setValidation(null);
                setFilesInfo(null);
              }}
            >
              <Plus size={14} />
              新建 Skill
            </button>
            <button type="button" className="icon-button" onClick={onClose} aria-label="关闭 Skill 管理">
              <X size={16} />
            </button>
          </div>
        </header>

        {localError && (
          <div className="agent-error-box agent-skill-error">
            <AlertTriangle size={14} />
            <span>{localError}</span>
          </div>
        )}

        <div className="agent-skill-modal-body">
          <aside className="agent-skill-list">
            {skills.map((skill) => (
              <button
                key={skill.id}
                type="button"
                className={`agent-skill-list-item${!creating && selectedId === skill.id ? " active" : ""}${!skill.enabled ? " disabled" : ""}`}
                onClick={() => selectSkillItem(skill)}
              >
                <div className="agent-skill-item-top">
                  <strong>{skill.name}</strong>
                  {skill.slash && <code>{skill.slash}</code>}
                </div>
                <small>{skill.description || skill.id}</small>
                <div className="agent-skill-item-badges">
                  <span className="pill-source">
                    {skill.source === "builtin" ? "内置" : skill.source === "user_override" ? "已覆盖内置" : "自定义"}
                  </span>
                  {skill.hasCode && (
                    <span className={`pill-trust trust-${skill.trustStatus}`}>
                      {skill.trustStatus === "trusted"
                        ? "含脚本·已信任"
                        : skill.trustStatus === "modified"
                          ? "脚本已变更·需重审"
                          : "含脚本·待审核"}
                    </span>
                  )}
                  {!skill.enabled && <span className="pill-disabled">已禁用</span>}
                </div>
              </button>
            ))}
          </aside>

          <section className="agent-skill-editor-pane">
            {selectedSkill && (
              <div className="agent-skill-toolbar">
                <div className="agent-skill-toolbar-meta">
                  <strong>{selectedSkill.name}</strong>
                  <span>ID: <code>{selectedSkill.id}</code></span>
                  <span>作用域: {selectedSkill.scopes.join(", ")}</span>
                </div>
                <div className="agent-skill-toolbar-btns">
                  <button type="button" onClick={() => void handleToggle(selectedSkill)} disabled={busy}>
                    {selectedSkill.enabled ? "禁用" : "启用"}
                  </button>
                  <a
                    className="export-link secondary"
                    href={agentApi.exportSkillUrl(selectedSkill.id)}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <Download size={13} />
                    导出 .md
                  </a>
                  {selectedSkill.source === "user_override" && (
                    <button type="button" onClick={() => void handleReset(selectedSkill)} disabled={busy}>
                      <RotateCcw size={13} />
                      恢复默认
                    </button>
                  )}
                  {selectedSkill.source === "user" && (
                    <button type="button" className="danger-button" onClick={() => void handleDelete(selectedSkill)} disabled={busy}>
                      <Trash2 size={13} />
                      删除
                    </button>
                  )}
                </div>
              </div>
            )}

            {selectedSkill?.hasCode && (
              <div className={`agent-skill-trust-panel trust-${selectedSkill.trustStatus}`}>
                <div className="agent-skill-trust-header">
                  {selectedSkill.trustStatus === "trusted" ? (
                    <ShieldCheck size={16} />
                  ) : (
                    <ShieldAlert size={16} />
                  )}
                  <div>
                    <strong>
                      {selectedSkill.trustStatus === "trusted"
                        ? "已审核并信任该代码型 Skill 包"
                        : selectedSkill.trustStatus === "modified"
                          ? "检测到脚本文件在信任后发生变更，已自动锁定"
                          : "该 Skill 包附带可执行代码/外部工具，启用前请自行审核安全性"}
                    </strong>
                    {selectedSkill.contentSha256 && (
                      <small>SHA-256 指纹：{selectedSkill.contentSha256.slice(0, 20)}…</small>
                    )}
                  </div>
                </div>

                {filesInfo && filesInfo.files.length > 0 && (
                  <div className="agent-skill-code-audit">
                    <div className="agent-skill-file-tabs">
                      {filesInfo.files.map((f) => (
                        <button
                          key={f.path}
                          type="button"
                          className={activeFileObj?.path === f.path ? "active" : ""}
                          onClick={() => setActiveCodeFilePath(f.path)}
                        >
                          <FileCode2 size={12} />
                          {f.path}
                        </button>
                      ))}
                    </div>
                    <pre className="agent-skill-code-viewer">{activeFileObj?.content || ""}</pre>
                  </div>
                )}

                <p className="agent-skill-disclaimer">
                  {filesInfo?.disclaimer || disclaimer}
                </p>

                {selectedSkill.trustStatus !== "trusted" ? (
                  <div className="agent-skill-trust-actions">
                    <label className="check-row">
                      <input
                        type="checkbox"
                        checked={disclaimerAccepted}
                        onChange={(e) => setDisclaimerAccepted(e.target.checked)}
                      />
                      我已自行审核上述代码并承担安全风险，知晓本软件不对第三方/自定义 Skill 负责
                    </label>
                    <button
                      type="button"
                      className="primary-action"
                      disabled={busy || !disclaimerAccepted}
                      onClick={() => void handleTrust(selectedSkill)}
                    >
                      <ShieldCheck size={14} />
                      信任并允许调用
                    </button>
                  </div>
                ) : (
                  <div className="agent-skill-trust-actions">
                    <button type="button" onClick={() => void handleRevokeTrust(selectedSkill)} disabled={busy}>
                      撤销信任
                    </button>
                  </div>
                )}
              </div>
            )}

            <label className="agent-skill-markdown-label">
              <span>{creating ? "新建 SKILL.md（YAML Frontmatter + Markdown 指令）" : "SKILL.md 源码编辑"}</span>
              <textarea
                className="agent-skill-markdown-editor"
                value={draftMarkdown}
                onChange={(e) => setDraftMarkdown(e.target.value)}
                spellCheck={false}
              />
            </label>

            {validation && (
              <div className={`agent-skill-validation ${validation.ok ? "ok" : "error"}`}>
                <strong>
                  {validation.ok ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
                  {validation.ok ? "校验通过" : "存在配置错误"}
                </strong>
                {validation.errors.map((err, i) => (
                  <p key={`e-${i}`} className="val-err">• {err}</p>
                ))}
                {validation.warnings.map((w, i) => (
                  <p key={`w-${i}`} className="val-warn">• 提示：{w}</p>
                ))}
              </div>
            )}

            <div className="agent-skill-footer-actions">
              <button type="button" onClick={() => void handleValidate()} disabled={busy || !draftMarkdown.trim()}>
                校验语法
              </button>
              <button
                type="button"
                className="primary-action"
                onClick={() => void handleSave()}
                disabled={busy || !draftMarkdown.trim()}
              >
                <Save size={14} />
                {creating ? "创建 Skill" : "保存更改"}
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
