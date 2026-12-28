import {
  Activity,
  CheckCircle2,
  Download,
  Loader2,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
  Trash2,
  Upload,
  XCircle
} from "lucide-react";
import { type MutableRefObject, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { agentApi, type SaveProviderPayload } from "../../lib/agent-api";
import type {
  LLMProviderPreset,
  LLMProviderProfile,
  LLMRoutingConfig,
  ModelTier,
  ProviderModelItem
} from "../../types";

type ProviderHubPanelProps = {
  setMessage: (msg: string) => void;
  onImported?: () => void | Promise<void>;
  languageSlot?: ReactNode;
  onRoutingDirtyChange?: (dirty: boolean) => void;
  routingSaveHandleRef?: MutableRefObject<(() => Promise<boolean>) | null>;
};

const TIER_META: Array<{ id: ModelTier; label: string; hint: string }> = [
  { id: "fast", label: "极速档", hint: "术语解释、轻量页码查询（划词翻译默认跟随）" },
  { id: "balanced", label: "主力档", hint: "Agent 日常精读对话与工具调用" },
  { id: "reasoning", label: "强推理档", hint: "深度公式与方法拆解、跨论文综述对比" }
];

function normalizeRoutingConfig(raw: LLMRoutingConfig): LLMRoutingConfig {
  return {
    ...raw,
    translation: {
      providerId: raw.translation?.providerId ?? "",
      model: raw.translation?.providerId ? (raw.translation?.model ?? "") : ""
    }
  };
}

type DraftProvider = {
  id?: string;
  name: string;
  preset: string;
  protocol: "openai_compatible" | "ollama";
  baseUrl: string;
  apiKey: string;
  apiKeySet: boolean;
  apiMode: "chat_completions" | "responses";
  apiPath: string;
  defaultModel: string;
  modelsText: string;
  enabled: boolean;
};

function providerToDraft(p: LLMProviderProfile): DraftProvider {
  return {
    id: p.id,
    name: p.name,
    preset: p.preset,
    protocol: p.protocol,
    baseUrl: p.baseUrl,
    apiKey: "",
    apiKeySet: p.apiKeySet,
    apiMode: p.apiMode,
    apiPath: p.apiPath,
    defaultModel: p.defaultModel,
    modelsText: p.models.map((m) => m.id).join("\n"),
    enabled: p.enabled
  };
}

export function ProviderHubPanel({
  setMessage,
  onImported,
  languageSlot,
  onRoutingDirtyChange,
  routingSaveHandleRef
}: ProviderHubPanelProps) {
  const [providers, setProviders] = useState<LLMProviderProfile[]>([]);
  const [presets, setPresets] = useState<LLMProviderPreset[]>([]);
  const [routing, setRouting] = useState<LLMRoutingConfig | null>(null);
  const [savedRoutingSnapshot, setSavedRoutingSnapshot] = useState("");
  const [editing, setEditing] = useState<DraftProvider | null>(null);
  const [fetchedModels, setFetchedModels] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testingAll, setTestingAll] = useState(false);
  const [fetchingModelsId, setFetchingModelsId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const importRef = useRef<HTMLInputElement>(null);
  const routingRef = useRef<LLMRoutingConfig | null>(null);
  routingRef.current = routing;

  const routingDirty = Boolean(
    routing && savedRoutingSnapshot && JSON.stringify(normalizeRoutingConfig(routing)) !== savedRoutingSnapshot
  );

  useEffect(() => {
    onRoutingDirtyChange?.(routingDirty);
  }, [routingDirty, onRoutingDirtyChange]);

  async function loadHub() {
    setError("");
    try {
      const res = await agentApi.listProviders();
      setProviders(res.items);
      setPresets(res.presets);
      const normalized = normalizeRoutingConfig(res.routing);
      setRouting(normalized);
      setSavedRoutingSnapshot(JSON.stringify(normalized));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  useEffect(() => {
    void loadHub();
  }, []);

  function startFromPreset(preset?: LLMProviderPreset) {
    setFetchedModels([]);
    if (preset) {
      setEditing({
        name: preset.name,
        preset: preset.id,
        protocol: preset.protocol,
        baseUrl: preset.baseUrl,
        apiKey: "",
        apiKeySet: false,
        apiMode: preset.apiMode,
        apiPath: "",
        defaultModel: preset.suggestedModels[0] || "",
        modelsText: preset.suggestedModels.join("\n"),
        enabled: true
      });
    } else {
      setEditing({
        name: "新模型渠道",
        preset: "custom",
        protocol: "openai_compatible",
        baseUrl: "https://api.openai.com/v1",
        apiKey: "",
        apiKeySet: false,
        apiMode: "chat_completions",
        apiPath: "",
        defaultModel: "",
        modelsText: "",
        enabled: true
      });
    }
  }

  async function handleSaveProvider() {
    if (!editing) return;
    setBusy(true);
    setError("");
    try {
      const modelsList = editing.modelsText
        .split(/[\n,]/)
        .map((s) => s.trim())
        .filter(Boolean);
      const payload: SaveProviderPayload = {
        name: editing.name.trim(),
        preset: editing.preset,
        protocol: editing.protocol,
        baseUrl: editing.baseUrl.trim(),
        apiMode: editing.apiMode,
        apiPath: editing.apiPath.trim(),
        defaultModel: editing.defaultModel.trim() || modelsList[0] || "",
        models: modelsList,
        enabled: editing.enabled
      };
      if (editing.apiKey.trim()) {
        payload.apiKey = editing.apiKey.trim();
      }
      if (editing.id) {
        await agentApi.updateProvider(editing.id, payload);
        setMessage(`已更新模型渠道：${editing.name}`);
      } else {
        await agentApi.createProvider(payload);
        setMessage(`已新增模型渠道：${editing.name}`);
      }
      setEditing(null);
      setFetchedModels([]);
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteProvider(id: string, name: string) {
    setBusy(true);
    setError("");
    try {
      await agentApi.deleteProvider(id);
      if (editing?.id === id) {
        setEditing(null);
      }
      setMessage(`已删除模型渠道：${name}`);
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleProvider(p: LLMProviderProfile) {
    setBusy(true);
    setError("");
    try {
      await agentApi.updateProvider(p.id, { enabled: !p.enabled });
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleTestOne(id: string) {
    setTestingId(id);
    setError("");
    try {
      const res = await agentApi.testProvider(id);
      setMessage(res.ok ? `测速通过 (${res.elapsedMs}ms)：${res.model}` : `测速失败：${res.message}`);
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingId(null);
    }
  }

  async function handleTestAll() {
    setTestingAll(true);
    setError("");
    try {
      const res = await agentApi.testAllProviders();
      const okCount = res.items.filter((i) => i.ok).length;
      setMessage(`全渠道测活完成：${okCount}/${res.total} 个可用`);
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingAll(false);
    }
  }

  async function handleFetchModels(id: string) {
    setFetchingModelsId(id);
    setError("");
    try {
      const res = await agentApi.fetchProviderModels(id);
      setFetchedModels(res.models.map((m) => m.id));
      setMessage(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setFetchingModelsId(null);
    }
  }

  function addModelToDraft(modelId: string) {
    if (!editing) return;
    const existing = editing.modelsText
      .split(/[\n,]/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!existing.includes(modelId)) {
      existing.push(modelId);
    }
    setEditing({
      ...editing,
      defaultModel: editing.defaultModel || modelId,
      modelsText: existing.join("\n")
    });
  }

  const handleSaveRouting = useCallback(
    async (next: LLMRoutingConfig, options?: { silent?: boolean }): Promise<boolean> => {
      setBusy(true);
      setError("");
      try {
        const normalizedInput = normalizeRoutingConfig(next);
        const saved = normalizeRoutingConfig(await agentApi.saveRouting(normalizedInput));
        setRouting(saved);
        setSavedRoutingSnapshot(JSON.stringify(saved));
        if (!options?.silent) {
          setMessage("已保存场景路由、翻译模型与备用线路配置。");
        }
        return true;
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
        return false;
      } finally {
        setBusy(false);
      }
    },
    [setMessage]
  );

  useEffect(() => {
    if (!routingSaveHandleRef) return;
    routingSaveHandleRef.current = async () => {
      if (!routingRef.current) return true;
      return handleSaveRouting(routingRef.current, { silent: true });
    };
    return () => {
      routingSaveHandleRef.current = null;
    };
  }, [routingSaveHandleRef, handleSaveRouting]);

  async function handleExport() {
    try {
      const data = await agentApi.exportProviders();
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "aireadlab-ai-config.json";
      a.click();
      URL.revokeObjectURL(url);
      setMessage("已导出完整 AI 配置 JSON（含模型渠道、路由、Embedding 与 Reranker，不含 API Key）。");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleImportFile(file: File) {
    setBusy(true);
    setError("");
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const res = await agentApi.importProviders({
        providers: Array.isArray(parsed.providers) ? parsed.providers : [],
        routing: parsed.routing,
        embedding: parsed.embedding && typeof parsed.embedding === "object" ? parsed.embedding : undefined,
        reranker: parsed.reranker && typeof parsed.reranker === "object" ? parsed.reranker : undefined,
        defaultLanguage: typeof parsed.defaultLanguage === "string" ? parsed.defaultLanguage : undefined
      });
      setMessage(
        res.retrievalImported
          ? `已导入 ${res.imported} 个模型渠道及 Embedding / Reranker 配置（不含 API Key，请补填密钥）。`
          : `已导入 ${res.imported} 个模型渠道配置。`
      );
      await loadHub();
      await onImported?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const enabledProviders = providers.filter((p) => p.enabled);

  function modelsForProvider(providerId: string): ProviderModelItem[] {
    const found = providers.find((p) => p.id === providerId);
    if (!found) return [];
    if (found.models.length > 0) return found.models;
    return found.defaultModel ? [{ id: found.defaultModel, label: found.defaultModel, tiers: [], enabled: true }] : [];
  }

  return (
    <div className="provider-hub-sections" data-testid="provider-hub-panel">
      {/* 卡片 1：模型渠道池 */}
      <section className="settings-card">
        <div className="settings-card-header" data-tour-id="settings-ai">
          <div>
            <h3>模型渠道</h3>
            <p>管理已接入的大模型服务，独立保存 API Key，支持一键测速与脱敏导入导出（含检索配置）。</p>
          </div>
          <div className="provider-hub-toolbar-actions">
            <input
              ref={importRef}
              type="file"
              accept=".json,application/json"
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void handleImportFile(f);
                e.target.value = "";
              }}
            />
            <button type="button" onClick={() => void handleTestAll()} disabled={testingAll || enabledProviders.length === 0}>
              {testingAll ? <Loader2 size={14} className="spin" /> : <Activity size={14} />}
              全渠道测活
            </button>
            <button type="button" onClick={() => void handleExport()} title="导出模型渠道、路由、Embedding 与 Reranker 配置（不含 API Key）">
              <Download size={14} />
              导出配置
            </button>
            <button type="button" onClick={() => importRef.current?.click()} disabled={busy} title="导入他人分享的 AI 配置文件">
              <Upload size={14} />
              导入配置
            </button>
            <button type="button" className="primary-action" onClick={() => startFromPreset()}>
              <Plus size={14} />
              新增渠道
            </button>
          </div>
        </div>

        {presets.length > 0 && (
          <div className="provider-preset-strip">
            <span className="provider-preset-label">快速添加</span>
            <div className="provider-preset-chips">
              {presets.map((preset) => (
                <button key={preset.id} type="button" onClick={() => startFromPreset(preset)}>
                  + {preset.name}
                </button>
              ))}
            </div>
          </div>
        )}

        {error && <p className="provider-hub-error">{error}</p>}

        <div className="provider-card-grid">
          {providers.map((p) => (
            <article key={p.id} className={`provider-card${!p.enabled ? " disabled" : ""}${editing?.id === p.id ? " editing" : ""}`}>
              <div className="provider-card-header">
                <div className="provider-card-title-group">
                  <strong>{p.name}</strong>
                  <span className="provider-card-url" title={p.baseUrl || "未配置地址"}>
                    {p.protocol === "ollama" ? "Ollama" : p.apiMode === "responses" ? "Responses" : "OpenAI Chat"} ·{" "}
                    {p.baseUrl || "未配置地址"}
                  </span>
                </div>
                <span className={`provider-health-pill status-${p.lastStatus || "unknown"}`}>
                  {p.lastStatus === "ok" ? (
                    <>
                      <CheckCircle2 size={12} /> {p.lastLatencyMs ?? 0}ms
                    </>
                  ) : p.lastStatus === "error" ? (
                    <>
                      <XCircle size={12} /> 异常
                    </>
                  ) : (
                    "未测活"
                  )}
                </span>
              </div>

              <div className="provider-card-meta">
                <span>
                  默认模型：<b>{p.defaultModel || "未设置"}</b>
                </span>
                <span>模型数：{p.models.length}</span>
                <span>{p.protocol === "ollama" ? "本地免 Key" : p.apiKeySet ? "Key 已保存" : "未填 Key"}</span>
              </div>

              {p.lastStatus === "error" && p.lastError && <p className="provider-card-error">{p.lastError}</p>}

              <div className="provider-card-actions">
                <button type="button" onClick={() => void handleTestOne(p.id)} disabled={testingId === p.id}>
                  {testingId === p.id ? <Loader2 size={13} className="spin" /> : <Activity size={13} />}
                  测速
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEditing(providerToDraft(p));
                    setFetchedModels([]);
                  }}
                >
                  编辑
                </button>
                <button type="button" onClick={() => void handleToggleProvider(p)} disabled={busy}>
                  {p.enabled ? "停用" : "启用"}
                </button>
                {providers.length > 1 && (
                  <button
                    type="button"
                    className="danger-button provider-card-delete"
                    onClick={() => void handleDeleteProvider(p.id, p.name)}
                    disabled={busy}
                    title="删除渠道"
                    aria-label={`删除渠道 ${p.name}`}
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>

        {editing && (
          <div className="provider-editor-box" data-testid="provider-editor">
            <div className="provider-editor-header">
              <strong>{editing.id ? `编辑渠道 · ${editing.name}` : "新增模型渠道"}</strong>
              <button type="button" onClick={() => setEditing(null)}>取消</button>
            </div>
            <div className="provider-editor-grid">
              <label>
                渠道名称
                <input value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
              </label>
              <label>
                协议类型
                <select
                  value={editing.protocol}
                  onChange={(e) =>
                    setEditing({
                      ...editing,
                      protocol: e.target.value as "openai_compatible" | "ollama",
                      baseUrl:
                        e.target.value === "ollama" && !editing.baseUrl.includes("11434")
                          ? "http://127.0.0.1:11434"
                          : editing.baseUrl
                    })
                  }
                >
                  <option value="openai_compatible">OpenAI-compatible（官方 / 中转 / 本地 vLLM）</option>
                  <option value="ollama">本地 Ollama</option>
                </select>
              </label>
              <label className="wide">
                Base URL
                <input value={editing.baseUrl} onChange={(e) => setEditing({ ...editing, baseUrl: e.target.value })} placeholder="https://api.deepseek.com/v1" />
              </label>
              {editing.protocol === "openai_compatible" && (
                <>
                  <label>
                    API Key
                    <input
                      type="password"
                      value={editing.apiKey}
                      onChange={(e) => setEditing({ ...editing, apiKey: e.target.value })}
                      placeholder={editing.apiKeySet ? "已保存，留空则不修改" : "sk-..."}
                    />
                  </label>
                  <label>
                    接口模式
                    <select
                      value={editing.apiMode}
                      onChange={(e) => setEditing({ ...editing, apiMode: e.target.value as "chat_completions" | "responses" })}
                    >
                      <option value="chat_completions">Chat Completions (/chat/completions)</option>
                      <option value="responses">Responses API (/responses)</option>
                    </select>
                  </label>
                </>
              )}
              <label>
                默认模型
                <input value={editing.defaultModel} onChange={(e) => setEditing({ ...editing, defaultModel: e.target.value })} placeholder="deepseek-chat" />
              </label>
              {editing.protocol === "openai_compatible" && (
                <label>
                  自定义路径（可选）
                  <input value={editing.apiPath} onChange={(e) => setEditing({ ...editing, apiPath: e.target.value })} placeholder="留空自动拼接" />
                </label>
              )}
              <label className="wide">
                可用模型列表（每行一个，将在 AI 助手模型选择器中展示）
                <textarea
                  rows={4}
                  value={editing.modelsText}
                  onChange={(e) => setEditing({ ...editing, modelsText: e.target.value })}
                  placeholder={"deepseek-chat\ndeepseek-reasoner"}
                />
              </label>
            </div>

            {editing.id && (
              <div className="provider-fetch-models">
                <button
                  type="button"
                  onClick={() => void handleFetchModels(editing.id!)}
                  disabled={fetchingModelsId === editing.id}
                >
                  {fetchingModelsId === editing.id ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} />}
                  在线拉取可用模型列表
                </button>
                {fetchedModels.length > 0 && (
                  <div className="provider-fetched-chips">
                    {fetchedModels.slice(0, 40).map((mid) => (
                      <button key={mid} type="button" onClick={() => addModelToDraft(mid)}>
                        + {mid}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div className="provider-editor-footer">
              <button type="button" className="primary-action" onClick={() => void handleSaveProvider()} disabled={busy || !editing.name.trim()}>
                <Save size={14} />
                保存渠道
              </button>
            </div>
          </div>
        )}
      </section>

      {/* 卡片 2：场景路由与语言偏好 */}
      {routing && (
        <section className="settings-card" data-testid="provider-routing-box">
          <div className="settings-card-header" data-tour-id="settings-routing">
            <div>
              <h3 className="settings-card-title-with-icon">
                <Sparkles size={15} />
                场景路由与备用线路
              </h3>
              <p>开启自动选模后，系统会按任务复杂度分发给对应档位；主线路超时或限流时自动切换备用线路。</p>
            </div>
            <label className="provider-auto-toggle">
              <input
                type="checkbox"
                checked={routing.autoRoutingEnabled}
                onChange={(e) => setRouting({ ...routing, autoRoutingEnabled: e.target.checked })}
              />
              <span>开启自动选模</span>
            </label>
          </div>

          <div className="provider-tier-table">
            <div className="provider-tier-head" aria-hidden="true">
              <span>任务档位</span>
              <span>服务渠道</span>
              <span>指定模型</span>
            </div>
            {TIER_META.map((tier) => {
              const slot = routing.slots[tier.id] || { providerId: "", model: "" };
              const modelOpts = modelsForProvider(slot.providerId);
              return (
                <div key={tier.id} className="provider-tier-row">
                  <div className="provider-tier-label">
                    <strong>{tier.label}</strong>
                    <small>{tier.hint}</small>
                  </div>
                  <select
                    aria-label={`${tier.label} 供应商`}
                    value={slot.providerId}
                    onChange={(e) => {
                      const nextPid = e.target.value;
                      const nextModels = modelsForProvider(nextPid);
                      setRouting({
                        ...routing,
                        slots: {
                          ...routing.slots,
                          [tier.id]: {
                            providerId: nextPid,
                            model: nextModels[0]?.id || ""
                          }
                        }
                      });
                    }}
                  >
                    {providers.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {!p.enabled ? "（已停用）" : ""}
                      </option>
                    ))}
                  </select>
                  <input
                    aria-label={`${tier.label} 模型`}
                    list={`tier-models-${tier.id}`}
                    value={slot.model}
                    onChange={(e) =>
                      setRouting({
                        ...routing,
                        slots: {
                          ...routing.slots,
                          [tier.id]: { ...slot, model: e.target.value }
                        }
                      })
                    }
                    placeholder="填写或选择模型名"
                  />
                  <datalist id={`tier-models-${tier.id}`}>
                    {modelOpts.map((m) => (
                      <option key={m.id} value={m.id} />
                    ))}
                  </datalist>
                </div>
              );
            })}
          </div>

          <div className="provider-fallback-section">
            <div className="provider-fallback-header">
              <div>
                <strong>故障备用线路</strong>
                <small>主线路请求失败时按列表顺序依次重试。</small>
              </div>
              <button
                type="button"
                onClick={() => {
                  const first = enabledProviders[0] ?? providers[0];
                  if (!first) return;
                  setRouting({
                    ...routing,
                    fallbacks: [...routing.fallbacks, { providerId: first.id, model: first.defaultModel || "" }]
                  });
                }}
              >
                <Plus size={13} /> 添加备用线路
              </button>
            </div>
            {routing.fallbacks.length === 0 ? (
              <small className="provider-fallback-empty">暂未配置备用线路；主线路不可用时将直接提示错误。</small>
            ) : (
              <div className="provider-fallback-list">
                {routing.fallbacks.map((fb, idx) => (
                  <div key={idx} className="provider-fallback-row">
                    <span>#{idx + 1}</span>
                    <select
                      value={fb.providerId}
                      onChange={(e) => {
                        const nextPid = e.target.value;
                        const nextModels = modelsForProvider(nextPid);
                        const nextList = [...routing.fallbacks];
                        nextList[idx] = { providerId: nextPid, model: nextModels[0]?.id || "" };
                        setRouting({ ...routing, fallbacks: nextList });
                      }}
                    >
                      {providers.map((p) => (
                        <option key={p.id} value={p.id}>{p.name}</option>
                      ))}
                    </select>
                    <input
                      value={fb.model}
                      onChange={(e) => {
                        const nextList = [...routing.fallbacks];
                        nextList[idx] = { ...fb, model: e.target.value };
                        setRouting({ ...routing, fallbacks: nextList });
                      }}
                      placeholder="备用模型名"
                    />
                    <button
                      type="button"
                      className="icon-button"
                      onClick={() =>
                        setRouting({
                          ...routing,
                          fallbacks: routing.fallbacks.filter((_, i) => i !== idx)
                        })
                      }
                      aria-label="移除备用线路"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="provider-translation-section" data-tour-id="settings-translation-model">
            <div className="provider-translation-row">
              <div className="provider-tier-label">
                <strong>划词翻译模型</strong>
                <small>PDF 划词翻译与快捷译文卡片使用的模型；默认跟随极速档，也可单独指定渠道与模型。</small>
              </div>
              {(() => {
                const trSlot = routing.translation ?? { providerId: "", model: "" };
                const trModels = trSlot.providerId ? modelsForProvider(trSlot.providerId) : [];
                const fastModelName = routing.slots.fast?.model || "";
                const fastProviderName =
                  providers.find((p) => p.id === routing.slots.fast?.providerId)?.name || "";
                const followHint = fastModelName
                  ? `跟随极速档（${fastProviderName ? `${fastProviderName} / ` : ""}${fastModelName}）`
                  : "跟随极速档";
                return (
                  <>
                    <select
                      aria-label="划词翻译供应商"
                      value={trSlot.providerId}
                      onChange={(e) => {
                        const nextPid = e.target.value;
                        if (!nextPid) {
                          setRouting({
                            ...routing,
                            translation: { providerId: "", model: "" }
                          });
                          return;
                        }
                        const nextModels = modelsForProvider(nextPid);
                        setRouting({
                          ...routing,
                          translation: {
                            providerId: nextPid,
                            model: nextModels[0]?.id || ""
                          }
                        });
                      }}
                    >
                      <option value="">跟随极速档（默认）</option>
                      {providers.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                          {!p.enabled ? "（已停用）" : ""}
                        </option>
                      ))}
                    </select>
                    <input
                      aria-label="划词翻译模型"
                      list="tier-models-translation"
                      disabled={!trSlot.providerId}
                      value={trSlot.providerId ? trSlot.model : ""}
                      onChange={(e) =>
                        setRouting({
                          ...routing,
                          translation: {
                            ...trSlot,
                            model: e.target.value
                          }
                        })
                      }
                      placeholder={trSlot.providerId ? "填写或选择模型名" : followHint}
                    />
                    <datalist id="tier-models-translation">
                      {trModels.map((m) => (
                        <option key={m.id} value={m.id} />
                      ))}
                    </datalist>
                  </>
                );
              })()}
            </div>
            {languageSlot && <div className="provider-language-divider">{languageSlot}</div>}
          </div>

          <div className="provider-routing-footer">
            {routingDirty && <span className="provider-routing-dirty-note">路由与翻译模型有未保存更改</span>}
            <button type="button" className="primary-action" onClick={() => void handleSaveRouting(routing)} disabled={busy}>
              <Save size={14} />
              保存路由与回退配置
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
