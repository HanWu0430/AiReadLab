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
import { useEffect, useRef, useState } from "react";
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
};

const TIER_META: Array<{ id: ModelTier; label: string; hint: string }> = [
  { id: "fast", label: "极速档 (fast)", hint: "PDF 划词翻译、术语解释、轻量页码查询" },
  { id: "balanced", label: "主力档 (balanced)", hint: "Agent 日常精读对话与工具调用" },
  { id: "reasoning", label: "强推理档 (reasoning)", hint: "深度公式/方法拆解、跨论文综述对比" }
];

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

export function ProviderHubPanel({ setMessage }: ProviderHubPanelProps) {
  const [providers, setProviders] = useState<LLMProviderProfile[]>([]);
  const [presets, setPresets] = useState<LLMProviderPreset[]>([]);
  const [routing, setRouting] = useState<LLMRoutingConfig | null>(null);
  const [editing, setEditing] = useState<DraftProvider | null>(null);
  const [fetchedModels, setFetchedModels] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testingAll, setTestingAll] = useState(false);
  const [fetchingModelsId, setFetchingModelsId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const importRef = useRef<HTMLInputElement>(null);

  async function loadHub() {
    setError("");
    try {
      const res = await agentApi.listProviders();
      setProviders(res.items);
      setPresets(res.presets);
      setRouting(res.routing);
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
        name: "新供应商渠道",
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
        setMessage(`已更新供应商渠道：${editing.name}`);
      } else {
        await agentApi.createProvider(payload);
        setMessage(`已新增供应商渠道：${editing.name}`);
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
      if (editing?.id === id) setEditing(null);
      setMessage(`已删除渠道：${name}`);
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
      setMessage(res.ok ? `${res.providerName}：${res.message}` : `${res.providerName} 测活失败：${res.message}`);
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
      setMessage(`全渠道测活完成：${okCount}/${res.total} 个渠道可用`);
      await loadHub();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingAll(false);
    }
  }

  async function handleFetchModels(providerId: string) {
    setFetchingModelsId(providerId);
    setError("");
    try {
      const res = await agentApi.fetchProviderModels(providerId);
      if (!res.ok) {
        setError(res.message);
      } else {
        setFetchedModels(res.models.map((m) => m.id));
        setMessage(res.message);
      }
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

  async function handleSaveRouting(next: LLMRoutingConfig) {
    setBusy(true);
    setError("");
    try {
      const saved = await agentApi.saveRouting(next);
      setRouting(saved);
      setMessage("已保存模型档位路由与备用回退配置。");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleExport() {
    try {
      const data = await agentApi.exportProviders();
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "aireadlab-providers.json";
      a.click();
      URL.revokeObjectURL(url);
      setMessage("已导出脱敏渠道配置 JSON（不含 API Key）。");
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
        routing: parsed.routing
      });
      setMessage(`已导入 ${res.imported} 个供应商渠道配置。`);
      await loadHub();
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
    <div className="provider-hub wide-field" data-testid="provider-hub-panel">
      <div className="provider-hub-toolbar" data-tour-id="settings-ai">
        <div className="provider-hub-toolbar-left">
          <strong>多供应商渠道池（CC-Switch / Cockpit 模式）</strong>
          <small>可同时保存多个官方 API、中转站与本地 Ollama，独立加密存储 Key，支持全渠道测速与自动回退。</small>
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
          <button type="button" onClick={() => void handleExport()}>
            <Download size={14} />
            导出
          </button>
          <button type="button" onClick={() => importRef.current?.click()} disabled={busy}>
            <Upload size={14} />
            导入
          </button>
          <button type="button" className="primary-action" onClick={() => startFromPreset()}>
            <Plus size={14} />
            新增渠道
          </button>
        </div>
      </div>

      {presets.length > 0 && (
        <div className="provider-preset-strip">
          <span>快捷模板：</span>
          {presets.map((preset) => (
            <button key={preset.id} type="button" onClick={() => startFromPreset(preset)}>
              + {preset.name}
            </button>
          ))}
        </div>
      )}

      {error && <p className="provider-hub-error">{error}</p>}

      <div className="provider-card-grid">
        {providers.map((p) => (
          <article key={p.id} className={`provider-card${!p.enabled ? " disabled" : ""}${editing?.id === p.id ? " editing" : ""}`}>
            <div className="provider-card-header">
              <div>
                <strong>{p.name}</strong>
                <small>
                  {p.protocol === "ollama" ? "Ollama" : p.apiMode === "responses" ? "OpenAI Responses" : "OpenAI Chat"} ·{" "}
                  {p.baseUrl || "未配置地址"}
                </small>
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
              <span>默认模型：{p.defaultModel || "未设置"}</span>
              <span>已配模型：{p.models.length} 个</span>
              <span>{p.protocol === "ollama" ? "本地免 Key" : p.apiKeySet ? "Key 已安全保存" : "未填 Key"}</span>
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
                <button type="button" className="danger-button" onClick={() => void handleDeleteProvider(p.id, p.name)} disabled={busy}>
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
            <strong>{editing.id ? `编辑渠道：${editing.name}` : "新增 AI 供应商渠道"}</strong>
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
                <option value="openai_compatible">OpenAI-compatible（官方/国内/中转）</option>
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
                自定义 Path（可选）
                <input value={editing.apiPath} onChange={(e) => setEditing({ ...editing, apiPath: e.target.value })} placeholder="留空自动拼接" />
              </label>
            )}
            <label className="wide">
              常用模型列表（每行一个，将在 AI 助手抽屉的模型下拉框中展示）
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

      {routing && (
        <div className="provider-routing-box" data-testid="provider-routing-box">
          <div className="provider-routing-header" data-tour-id="settings-routing">
            <div>
              <strong>
                <Sparkles size={14} /> 场景档位映射与故障回退（Router）
              </strong>
              <small>Auto 模式将按问题复杂度与 Skill 推荐档位自动分发；遇到 429/超时按备用链无缝切换。</small>
            </div>
            <label className="check-row">
              <input
                type="checkbox"
                checked={routing.autoRoutingEnabled}
                onChange={(e) => setRouting({ ...routing, autoRoutingEnabled: e.target.checked })}
              />
              开启 Auto 规则自动选模
            </label>
          </div>

          <div className="provider-tier-grid">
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
              <span>故障备用链（Fallback，按顺序重试）</span>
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
              <small className="provider-fallback-empty">未配置备用线路；主线路失败时会直接报错。</small>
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

          <div className="provider-routing-footer">
            <button type="button" className="primary-action" onClick={() => void handleSaveRouting(routing)} disabled={busy}>
              <Save size={14} />
              保存路由与回退配置
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
