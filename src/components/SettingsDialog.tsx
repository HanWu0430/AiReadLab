import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  CloudDownload,
  Copy,
  FileText,
  Link2,
  Loader2,
  RefreshCw,
  RotateCcw,
  Save,
  Settings as SettingsIcon,
  Sparkles,
  Trash2,
  X
} from "lucide-react";
import { api } from "../api";
import { DEFAULT_MENDELEY_REDIRECT_URI, MENDELEY_DEVELOPER_APPS_URL, emptySettings } from "../constants";
import { ProviderHubPanel } from "./agent/ProviderHubPanel";
import type {
  EmbeddingTestResult,
  KnowledgeDataSummary,
  KnowledgeEmbeddingStatus,
  LLMTestResult,
  MendeleyOAuthStatus,
  ReportTemplateSettings,
  ReportTemplateValidation,
  Settings,
  SyncDiagnostics,
  SyncHistoryItem
} from "../types";
import type { SettingsSectionId } from "../ui-types";
import {
  diagnosticStatusClass,
  diagnosticStatusLabel,
  formatDateTime,
  knowledgeEmbeddingStatusLabel,
  openExternalUrl,
  settingsSnapshot,
  sourceLabel,
  syncActionLabel,
  syncHistorySummary,
  syncStatusLabel,
  syncSummary
} from "../lib/utils";

const SETTINGS_SECTIONS: Array<{ id: SettingsSectionId; label: string; icon: JSX.Element; hint: string }> = [
  { id: "basic", label: "基础设置", icon: <SettingsIcon size={15} />, hint: "界面偏好、文献库联动" },
  { id: "ai", label: "AI 服务", icon: <Sparkles size={15} />, hint: "多渠道模型池、路由与 Embedding" }
];

export function SettingsDialog({
  onClose,
  onLibraryChanged,
  onSettingsChanged,
  onReplayOnboarding,
  setMessage
}: {
  onClose: () => void;
  onLibraryChanged: () => void;
  onSettingsChanged: (settings: Settings) => void;
  onReplayOnboarding: () => void;
  setMessage: (value: string) => void;
}) {
  const [settings, setSettings] = useState<Settings>(emptySettings);
  const [zoteroPath, setZoteroPath] = useState("");
  const [mendeleyPath, setMendeleyPath] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [exitConfirmOpen, setExitConfirmOpen] = useState(false);
  const [zoteroMessage, setZoteroMessage] = useState("");
  const [mendeleyMessage, setMendeleyMessage] = useState("");
  const [mendeleyOAuth, setMendeleyOAuth] = useState<MendeleyOAuthStatus | null>(null);
  const [mendeleyAuthorizationUrl, setMendeleyAuthorizationUrl] = useState("");
  const [mendeleyOAuthWaiting, setMendeleyOAuthWaiting] = useState(false);
  const [downloadMendeleyFiles, setDownloadMendeleyFiles] = useState(false);
  const [syncHistory, setSyncHistory] = useState<SyncHistoryItem[]>([]);
  const [syncDiagnostics, setSyncDiagnostics] = useState<SyncDiagnostics | null>(null);
  const [embeddingTest, setEmbeddingTest] = useState<EmbeddingTestResult | null>(null);
  const [embeddingTestedSnapshot, setEmbeddingTestedSnapshot] = useState<string | null>(null);
  const [embeddingTesting, setEmbeddingTesting] = useState(false);
  const [embeddingStatus, setEmbeddingStatus] = useState<KnowledgeEmbeddingStatus | null>(null);
  const [embeddingRebuilding, setEmbeddingRebuilding] = useState(false);
  const [knowledgeDataSummary, setKnowledgeDataSummary] = useState<KnowledgeDataSummary | null>(null);
  const [knowledgeDataClearing, setKnowledgeDataClearing] = useState(false);
  const [activeSection, setActiveSection] = useState<SettingsSectionId>("basic");
  const [savedSnapshot, setSavedSnapshot] = useState("");
  const sectionRefs = useRef<Record<SettingsSectionId, HTMLDivElement | null>>({
    basic: null,
    ai: null,
    templates: null
  });
  const contentRef = useRef<HTMLDivElement | null>(null);

  const currentSnapshot = useMemo(() => settingsSnapshot(settings, zoteroPath, mendeleyPath, null), [settings, zoteroPath, mendeleyPath]);
  const isDirty = !loading && currentSnapshot !== savedSnapshot;
  const isSaveDisabled = !isDirty || saving;
  const embeddingDraftConfigurationError = useMemo(() => {
    const provider = settings.embeddingProvider ?? "openai_compatible";
    if (provider === "disabled") {
      return "Embedding 已停用，请先选择一个接口。";
    }
    if (!(settings.embeddingModel ?? "").trim()) {
      return "请先填写 Embedding 模型名称。";
    }
    const hasApiKey = Boolean((settings.embeddingApiKey ?? "").trim() || settings.embeddingApiKeySet);
    if (provider === "openai_compatible" && !(settings.embeddingBaseUrl ?? "").trim() && !hasApiKey) {
      return "请填写 Embedding Base URL 或 API Key。";
    }
    return null;
  }, [settings.embeddingApiKey, settings.embeddingApiKeySet, settings.embeddingBaseUrl, settings.embeddingModel, settings.embeddingProvider]);
  const embeddingDraftSnapshot = useMemo(
    () =>
      JSON.stringify({
        provider: settings.embeddingProvider ?? "openai_compatible",
        baseUrl: (settings.embeddingBaseUrl ?? "").trim(),
        apiKey: settings.embeddingApiKey ?? "",
        apiKeySet: Boolean(settings.embeddingApiKeySet),
        model: (settings.embeddingModel ?? "").trim(),
        dimension: Number(settings.embeddingDimension ?? 1536),
        path: (settings.embeddingPath ?? "/embeddings").trim(),
        batchSize: Number(settings.embeddingBatchSize ?? 32)
      }),
    [
      settings.embeddingApiKey,
      settings.embeddingApiKeySet,
      settings.embeddingBaseUrl,
      settings.embeddingBatchSize,
      settings.embeddingDimension,
      settings.embeddingModel,
      settings.embeddingPath,
      settings.embeddingProvider
    ]
  );
  const embeddingDraftTestPassed = Boolean(embeddingTest?.ok && embeddingTestedSnapshot === embeddingDraftSnapshot);
  const embeddingDraftDiffersFromSaved = useMemo(() => {
    if (!embeddingStatus) {
      return false;
    }
    return (
      (settings.embeddingProvider ?? "openai_compatible") !== embeddingStatus.provider ||
      (settings.embeddingBaseUrl ?? "").trim() !== (embeddingStatus.baseUrl ?? "").trim() ||
      (settings.embeddingModel ?? "").trim() !== (embeddingStatus.model ?? "").trim() ||
      Number(settings.embeddingDimension ?? 1536) !== Number(embeddingStatus.dimension) ||
      (settings.embeddingPath ?? "/embeddings").trim() !== (embeddingStatus.path ?? "/embeddings").trim() ||
      Number(settings.embeddingBatchSize ?? 32) !== Number(embeddingStatus.batchSize) ||
      Boolean((settings.embeddingApiKey ?? "").trim())
    );
  }, [embeddingStatus, settings.embeddingApiKey, settings.embeddingBaseUrl, settings.embeddingBatchSize, settings.embeddingDimension, settings.embeddingModel, settings.embeddingPath, settings.embeddingProvider]);
  const mendeleyRedirectUri = settings.mendeleyRedirectUri || mendeleyOAuth?.redirectUri || DEFAULT_MENDELEY_REDIRECT_URI;
  const mendeleyHasClientId = Boolean((settings.mendeleyClientId ?? "").trim() || settings.mendeleyClientIdSet || mendeleyOAuth?.hasClientId);
  const mendeleyHasClientSecret = Boolean((settings.mendeleyClientSecret ?? "").trim() || settings.mendeleyClientSecretSet || mendeleyOAuth?.hasClientSecret);

  useEffect(() => {
    async function load() {
      try {
        const [value, oauthStatus, history, diagnostics, nextKnowledgeSummary] = await Promise.all([
          api.getSettings(),
          api.getMendeleyOAuthStatus(),
          api.getSyncHistory(),
          api.getSyncDiagnostics(),
          api.getKnowledgeDataSummary().catch(() => null)
        ]);
        const next = { ...emptySettings, ...value };
        const nextEmbeddingStatus = next.workspaceMode === "reading" ? null : await api.getKnowledgeEmbeddingStatus().catch(() => null);
        setSettings(next);
        onSettingsChanged(next);
        setZoteroPath(next.zoteroPath ?? "");
        setMendeleyPath(next.mendeleyPath ?? "");
        setMendeleyOAuth(oauthStatus);
        setSyncHistory(history);
        setSyncDiagnostics(diagnostics);
        setEmbeddingStatus(nextEmbeddingStatus);
        setKnowledgeDataSummary(nextKnowledgeSummary);
        setSavedSnapshot(settingsSnapshot(next, next.zoteroPath ?? "", next.mendeleyPath ?? "", null));
      } catch (error) {
        setMessage(error instanceof Error ? error.message : String(error));
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, [setMessage]);

  const scrollToSection = useCallback((sectionId: SettingsSectionId) => {
    setActiveSection(sectionId);
    const container = contentRef.current;
    const section = sectionRefs.current[sectionId];
    if (!container || !section) {
      return;
    }
    const containerRect = container.getBoundingClientRect();
    const sectionRect = section.getBoundingClientRect();
    container.scrollTo({
      top: Math.max(0, container.scrollTop + sectionRect.top - containerRect.top),
      behavior: "smooth"
    });
  }, []);

  const attemptClose = useCallback(() => {
    if (isDirty) {
      setExitConfirmOpen(true);
      return;
    }
    onClose();
  }, [isDirty, onClose]);

  const replayOnboardingFromSettings = useCallback(() => {
    if (isDirty && !window.confirm("有未保存的更改，确定要关闭设置并重新播放新手指引吗？")) {
      return;
    }
    onReplayOnboarding();
  }, [isDirty, onReplayOnboarding]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        if (exitConfirmOpen) {
          setExitConfirmOpen(false);
        } else {
          attemptClose();
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [attemptClose, exitConfirmOpen]);

  useEffect(() => {
    const container = contentRef.current;
    if (!container) {
      return;
    }
    const handleScroll = () => {
      const containerRect = container.getBoundingClientRect();
      const ranked = SETTINGS_SECTIONS.map((section) => {
        const element = sectionRefs.current[section.id];
        if (!element) {
          return null;
        }
        const rect = element.getBoundingClientRect();
        return {
          id: section.id,
          offset: Math.abs(rect.top - containerRect.top)
        };
      }).filter((item): item is { id: SettingsSectionId; offset: number } => Boolean(item));
      ranked.sort((left, right) => left.offset - right.offset);
      const next = ranked[0];
      if (next) {
        setActiveSection(next.id);
      }
    };
    handleScroll();
    container.addEventListener("scroll", handleScroll, { passive: true });
    return () => container.removeEventListener("scroll", handleScroll);
  }, [loading]);

  async function refreshSyncHistory() {
    const [history, diagnostics] = await Promise.all([api.getSyncHistory(), api.getSyncDiagnostics()]);
    setSyncHistory(history);
    setSyncDiagnostics(diagnostics);
  }

  async function refreshMendeleyOAuthStatus() {
    try {
      const [status, diagnostics] = await Promise.all([api.getMendeleyOAuthStatus(), api.getSyncDiagnostics()]);
      setMendeleyOAuth(status);
      setSyncDiagnostics(diagnostics);
      setMendeleyMessage(status.connected ? "Mendeley OAuth 已连接，可以同步官方库。" : "尚未检测到 OAuth 授权，请完成浏览器授权后再刷新。");
    } catch (error) {
      setMendeleyMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function save(closeAfterSave = false) {
    setSaving(true);
    try {
      const saved = await api.saveSettings({ ...settings, zoteroPath, mendeleyPath });
      const nextSettings = { ...emptySettings, ...saved };
      setSettings(nextSettings);
      onSettingsChanged(nextSettings);
      setSavedSnapshot(settingsSnapshot(nextSettings, zoteroPath, mendeleyPath, null));
      setExitConfirmOpen(false);
      setMessage(closeAfterSave ? "设置已保存" : "设置已保存并生效");
      if (closeAfterSave) {
        onClose();
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setSaving(false);
    }
  }

  async function checkZotero() {
    try {
      const result = await api.detectZotero(zoteroPath || undefined);
      setZoteroPath(result.path);
      setZoteroMessage(`${result.message} 路径：${result.path}，论文：${result.paperCount}，批注：${result.annotationCount}`);
    } catch (error) {
      setZoteroMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function importZoteroFromPath() {
    try {
      const result = await api.importZotero(zoteroPath || undefined);
      const syncedPath = result.path ?? zoteroPath;
      setZoteroPath(syncedPath);
      await api.saveSettings({ ...settings, zoteroPath: syncedPath, mendeleyPath });
      setMessage(syncSummary("Zotero 同步完成", result, { fileLabel: "PDF" }));
      await refreshSyncHistory();
      onLibraryChanged();
      onClose();
    } catch (error) {
      setZoteroMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function checkMendeley() {
    try {
      const result = await api.detectMendeley(mendeleyPath || undefined);
      setMendeleyPath(result.path);
      setMendeleyMessage(`${result.message} 路径：${result.path}，论文索引：${result.paperCount}，本地 PDF：${result.fileCount}`);
    } catch (error) {
      setMendeleyMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function importMendeleyLocal() {
    try {
      const result = await api.importMendeleyLocal(mendeleyPath || undefined);
      const syncedPath = result.path ?? mendeleyPath;
      setMendeleyPath(syncedPath);
      await api.saveSettings({ ...settings, zoteroPath, mendeleyPath: syncedPath });
      setMessage(syncSummary("Mendeley 本地导入完成", result, { fileLabel: "PDF" }));
      await refreshSyncHistory();
      onLibraryChanged();
      onClose();
    } catch (error) {
      setMendeleyMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function copyMendeleyText(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value);
      setMendeleyMessage(`${label}已复制。`);
    } catch {
      setMendeleyMessage(`无法自动复制，请手动复制：${value}`);
    }
  }

  async function connectMendeleyOAuth() {
    try {
      if (!mendeleyHasClientId || !mendeleyHasClientSecret) {
        setMendeleyMessage("请先完成第 1、2 步：注册 Mendeley 应用并填写 Client ID / Client Secret。");
        return;
      }
      await api.saveSettings({ ...settings, zoteroPath, mendeleyPath });
      const result = await api.connectMendeleyOAuth();
      setMendeleyAuthorizationUrl(result.authorizationUrl);
      const opened = await openExternalUrl(result.authorizationUrl);
      setMendeleyOAuthWaiting(true);
      setMendeleyMessage(
        opened
          ? "已打开系统浏览器。请在浏览器中登录 Mendeley / Elsevier 并点击“允许”，授权成功后本页会自动检测。"
          : "系统浏览器打开失败，请点击下方“打开授权页”或复制链接手动打开。授权成功后本页会自动检测。"
      );
    } catch (error) {
      setMendeleyMessage(error instanceof Error ? error.message : String(error));
    }
  }

  // 授权在系统浏览器中完成后，自动轮询状态并提示用户，无需手动刷新。
  useEffect(() => {
    if (!mendeleyOAuthWaiting) {
      return;
    }
    let attempts = 0;
    const timer = window.setInterval(async () => {
      attempts += 1;
      try {
        const status = await api.getMendeleyOAuthStatus();
        setMendeleyOAuth(status);
        if (status.connected) {
          setMendeleyOAuthWaiting(false);
          setMendeleyMessage("Mendeley OAuth 已连接，可以同步官方库。");
          return;
        }
      } catch {
        // 后端暂时不可用时继续等待，轮询上限后停止。
      }
      if (attempts >= 80) {
        setMendeleyOAuthWaiting(false);
        setMendeleyMessage("等待授权超时（约 3 分钟）。请确认已点击“允许”并检查回调地址是否一致，然后点击“刷新授权状态”。");
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [mendeleyOAuthWaiting]);

  async function disconnectMendeleyOAuth() {
    try {
      await api.disconnectMendeleyOAuth();
      const status = await api.getMendeleyOAuthStatus();
      setMendeleyOAuth(status);
      setMendeleyMessage("Mendeley OAuth 连接已断开。");
    } catch (error) {
      setMendeleyMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function syncMendeleyOfficial() {
    try {
      if (!mendeleyHasClientId || !mendeleyHasClientSecret) {
        setMendeleyMessage("同步 Mendeley 官方库前，需要先填写 Client ID / Client Secret，并完成 OAuth 授权。");
        return;
      }
      if (!mendeleyOAuth?.connected) {
        setMendeleyMessage("Mendeley 尚未授权。请点击“OAuth 连接”，在浏览器完成登录授权后，再刷新授权状态并同步官方库。");
        return;
      }
      await api.saveSettings({ ...settings, zoteroPath, mendeleyPath });
      const result = await api.syncMendeleyApi(downloadMendeleyFiles);
      const summary = syncSummary("Mendeley 官方库同步完成", result, { fileLabel: "文件", includeCollections: true, includeDownloads: true });
      setMendeleyMessage(summary);
      if (result.warnings?.length) {
        setMendeleyMessage(`${summary}；提示：${result.warnings.slice(0, 2).join("；")}`);
      }
      const status = await api.getMendeleyOAuthStatus();
      setMendeleyOAuth(status);
      await refreshSyncHistory();
      onLibraryChanged();
    } catch (error) {
      setMendeleyMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function refreshEmbeddingStatus() {
    try {
      const status = await api.getKnowledgeEmbeddingStatus();
      setEmbeddingStatus(status);
      setMessage(knowledgeEmbeddingStatusLabel(status));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function testEmbeddingConnection() {
    setEmbeddingTesting(true);
    setEmbeddingTest(null);
    setEmbeddingTestedSnapshot(null);
    try {
      const result = await api.testEmbeddingSettings(settings);
      setEmbeddingTest(result);
      if (result.ok) {
        setEmbeddingTestedSnapshot(embeddingDraftSnapshot);
        const dimensionSuffix = result.dimensionMatched === false ? "，维度需要调整" : "";
        setMessage(`Embedding 连接测试通过：${result.provider ?? "unknown"} / ${result.model ?? "unknown"} / ${result.dimension ?? "-"} 维${dimensionSuffix}`);
      }
    } catch (error) {
      setEmbeddingTest({
        ok: false,
        elapsedMs: 0,
        message: error instanceof Error ? error.message : String(error)
      });
    } finally {
      setEmbeddingTesting(false);
    }
  }

  async function rebuildEmbeddingIndex() {
    setEmbeddingRebuilding(true);
    try {
      const saved = await api.saveSettings({ ...settings, zoteroPath, mendeleyPath });
      const nextSettings = { ...emptySettings, ...saved };
      setSettings(nextSettings);
      onSettingsChanged(nextSettings);
      setSavedSnapshot(settingsSnapshot(nextSettings, zoteroPath, mendeleyPath, null));
      const targetLimit = Math.max(100, Math.min(500, embeddingStatus?.pending || embeddingStatus?.chunks || 100));
      const result = await api.rebuildKnowledgeEmbeddings({ limit: targetLimit });
      setEmbeddingStatus(result.status);
      const errorSuffix = result.errors.length ? `；失败示例：${result.errors[0]}` : "";
      const remainingSuffix = typeof result.remaining === "number" && result.remaining > 0 ? `，仍有 ${result.remaining} 个待处理` : "";
      setMessage(`语义索引已更新：本次处理 ${result.requested} 个，新增 ${result.generated} 个，失败 ${result.failed} 个${remainingSuffix}，待处理 ${result.status.pending} 个${errorSuffix}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setEmbeddingRebuilding(false);
    }
  }

  async function clearKnowledgeData() {
    if (!window.confirm("确定清理知识库索引吗？这会删除知识块和向量，但不会删除 PDF 正文、章节、批注、报告或研究主题。")) {
      return;
    }
    setKnowledgeDataClearing(true);
    try {
      const result = await api.clearKnowledgeIndex();
      setKnowledgeDataSummary(result.summary);
      setEmbeddingStatus(null);
      setMessage(`知识库索引已清理：删除 ${result.deleted.chunks} 个知识块和 ${result.deleted.vectors + result.deleted.failedVectors} 个向量记录。`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setKnowledgeDataClearing(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={attemptClose}>
      <div className="settings-modal" data-tour-id="settings-modal" onClick={(event) => event.stopPropagation()}>
        <header className="settings-header">
          <div className="settings-header-title">
            <h2>设置</h2>
            {isDirty && <span className="settings-dirty-indicator">未保存更改</span>}
          </div>
          <button onClick={attemptClose}>关闭</button>
        </header>
        {loading ? (
          <p className="settings-loading">正在加载设置</p>
        ) : (
          <div className="settings-layout">
            <aside className="settings-sidebar" aria-label="设置分类">
              {SETTINGS_SECTIONS.map((section) => (
                <button
                  key={section.id}
                  type="button"
                  className={`settings-nav-item ${activeSection === section.id ? "selected" : ""}`}
                  onClick={() => scrollToSection(section.id)}
                >
                  <span className="settings-nav-icon">{section.icon}</span>
                  <span className="settings-nav-body">
                    <strong>{section.label}</strong>
                    <small>{section.hint}</small>
                  </span>
                </button>
              ))}
            </aside>
            <div className="settings-content" ref={contentRef}>
              <div className="settings-grid">
		                <div className="settings-section settings-group-heading settings-category-heading wide-field" data-tour-id="settings-basic" ref={(element) => { sectionRefs.current.basic = element; }}>
              <h3>文献库联动</h3>
              <p>当前仅做只读同步，不写回 Zotero 或 Mendeley。</p>
                </div>
                <label className="wide-field">
              Zotero 数据库或目录
              <input value={zoteroPath} placeholder="%USERPROFILE%\\Zotero\\zotero.sqlite" onChange={(event) => setZoteroPath(event.target.value)} />
                </label>
                <div className="settings-actions wide-field">
              <button onClick={checkZotero}>检测 Zotero</button>
              <button onClick={importZoteroFromPath}>同步 Zotero</button>
                </div>
                {zoteroMessage && <p className="settings-note wide-field">{zoteroMessage}</p>}
                <label className="wide-field">
              Mendeley Reference Manager 数据目录
              <input value={mendeleyPath} placeholder="%APPDATA%\\Mendeley Reference Manager" onChange={(event) => setMendeleyPath(event.target.value)} />
                </label>
                <div className="mendeley-oauth-guide wide-field">
                  <div className="mendeley-oauth-guide-heading">
                    <div>
                      <h3>Mendeley 官方库 OAuth</h3>
                      <p>用于同步 Mendeley 云端文献、文件和批注。按下面 3 步完成绑定，授权成功后本页会自动检测。</p>
                    </div>
                    <button type="button" className="text-button" onClick={() => void openExternalUrl(MENDELEY_DEVELOPER_APPS_URL)}>
                      <Link2 size={15} />
                      打开开发者后台
                    </button>
                  </div>
                  <ol className="oauth-step-list">
                    <li>
                      <strong>注册应用</strong>
                      <span>在 Mendeley 开发者后台新建应用，Redirect URI 填为下方回调地址（可点“复制”）。</span>
                    </li>
                    <li>
                      <strong>填写凭据</strong>
                      <span>把应用生成的 Client ID / Secret 填到下方并保存。{mendeleyHasClientId && mendeleyHasClientSecret ? "（✓ 已填写）" : "（待填写）"}</span>
                    </li>
                    <li>
                      <strong>完成授权</strong>
                      <span>点击“OAuth 连接”，在系统浏览器中登录并允许；本页会自动检测到连接完成，无需手动刷新。</span>
                    </li>
                  </ol>
                  {mendeleyOAuth && (
                    <div className={`mendeley-oauth-status ${mendeleyOAuth.connected ? "connected" : ""}`}>
                      <span className="mendeley-oauth-status-dot" aria-hidden="true" />
                      <span>
                        {mendeleyOAuth.connected
                          ? `已连接${mendeleyOAuth.expiresAt ? ` · 授权到期：${formatDateTime(mendeleyOAuth.expiresAt)}` : ""}`
                          : mendeleyHasClientId && mendeleyHasClientSecret
                            ? "凭据已配置，尚未完成授权（继续第 3 步）"
                            : "尚未配置凭据（继续第 1、2 步）"}
                      </span>
                    </div>
                  )}
                  <label className="wide-field">
                    Mendeley OAuth Client ID
                    <input
                      value={settings.mendeleyClientId ?? ""}
                      placeholder={settings.mendeleyClientIdSet ? "已保存，留空则不修改" : "从 Mendeley 开发者后台复制 Client ID"}
                      onChange={(event) => setSettings({ ...settings, mendeleyClientId: event.target.value })}
                    />
                  </label>
                  <label className="wide-field">
                    Mendeley OAuth Client Secret
                    <input
                      type="password"
                      value={settings.mendeleyClientSecret ?? ""}
                      placeholder={settings.mendeleyClientSecretSet ? "已保存，留空则不修改" : "从 Mendeley 开发者后台复制 Client Secret"}
                      onChange={(event) => setSettings({ ...settings, mendeleyClientSecret: event.target.value })}
                    />
                  </label>
                  <label className="wide-field">
                    Mendeley OAuth Redirect URI
                    <div className="copyable-input-row">
                      <input
                        value={mendeleyRedirectUri}
                        onChange={(event) => setSettings({ ...settings, mendeleyRedirectUri: event.target.value })}
                      />
                      <button type="button" onClick={() => copyMendeleyText(mendeleyRedirectUri, "回调地址")}>
                        <Copy size={15} />
                        复制
                      </button>
                    </div>
                  </label>
                </div>
                <div className="settings-actions wide-field">
              <button onClick={checkMendeley}>检测 Mendeley</button>
              <button onClick={importMendeleyLocal}>导入本地缓存</button>
              <button onClick={connectMendeleyOAuth} disabled={mendeleyOAuthWaiting}>
                {mendeleyOAuthWaiting ? <Loader2 className="spin" size={15} /> : <Link2 size={15} />}
                {mendeleyOAuthWaiting ? "等待浏览器授权…" : "OAuth 连接"}
              </button>
              <button onClick={disconnectMendeleyOAuth} disabled={!mendeleyOAuth?.connected}>
                断开
              </button>
              <button onClick={refreshMendeleyOAuthStatus}>
                <RefreshCw size={15} />
                刷新授权状态
              </button>
              <button onClick={syncMendeleyOfficial} disabled={!mendeleyOAuth?.connected}>
                <CloudDownload size={15} />
                同步官方库
              </button>
                </div>
                {mendeleyOAuthWaiting && (
                  <p className="settings-note wide-field">正在等待浏览器授权完成… 本页每 2.5 秒自动检测一次，最多等待约 3 分钟。</p>
                )}
                {mendeleyAuthorizationUrl && (
                  <div className="oauth-link-panel wide-field">
                    <div>
                      <strong>授权链接已生成</strong>
                      <span>如果系统浏览器没有自动打开 Mendeley 登录页，可以手动打开或复制这个链接。授权成功后本页会自动检测。</span>
                    </div>
                    <div className="oauth-link-actions">
                      <button type="button" className="text-button" onClick={() => void openExternalUrl(mendeleyAuthorizationUrl)}>
                        <Link2 size={15} />
                        打开授权页
                      </button>
                      <button type="button" onClick={() => copyMendeleyText(mendeleyAuthorizationUrl, "授权链接")}>
                        <Copy size={15} />
                        复制授权链接
                      </button>
                    </div>
                    <code>{mendeleyAuthorizationUrl}</code>
                  </div>
                )}
                <label className="check-row wide-field">
              <input type="checkbox" checked={downloadMendeleyFiles} onChange={(event) => setDownloadMendeleyFiles(event.target.checked)} />
              同步官方库时同时下载 PDF 到本机应用目录
                </label>
                {mendeleyOAuth && (
                  <p className="settings-note wide-field">
                OAuth 状态：{mendeleyOAuth.connected ? "已连接" : "未连接"} · Client ID：{mendeleyOAuth.hasClientId ? "已配置" : "未配置"} · Secret：
                {mendeleyOAuth.hasClientSecret ? "已配置" : "未配置"} · 回调：{mendeleyOAuth.redirectUri}
                  </p>
                )}
                {mendeleyMessage && <p className="settings-note wide-field">{mendeleyMessage}</p>}
                {syncDiagnostics && (
                  <div className="settings-section wide-field sync-diagnostics-section">
                <div className="sync-history-heading">
                  <h3>同步诊断 / 验收结果</h3>
                  <button type="button" className="icon-button" onClick={refreshSyncHistory} title="刷新同步诊断">
                    <RefreshCw size={14} />
                  </button>
                </div>
                <div className="diagnostic-summary">
                  <span>数据目录：{syncDiagnostics.dataDir}</span>
                  <span>
                    本地库：{syncDiagnostics.libraryCounts.papers} 篇论文 · {syncDiagnostics.libraryCounts.files} 个文件 · {syncDiagnostics.libraryCounts.annotations} 条批注
                  </span>
                  {syncDiagnostics.fileHealth && (
                    <span>
                      文件健康：{syncDiagnostics.fileHealth.counts.papersWithAvailableFiles} 篇可阅读 · {syncDiagnostics.fileHealth.counts.papersWithoutFiles} 篇无 PDF ·{" "}
                      {syncDiagnostics.fileHealth.counts.papersWithRemoteFiles} 篇云端未下载 ·{" "}
                      {syncDiagnostics.fileHealth.counts.papersWithMissingFiles} 篇文件丢失
                    </span>
                  )}
                  {syncDiagnostics.latestMendeleySync ? (
                    <span>
                      最近 Mendeley 云端同步：{formatDateTime(syncDiagnostics.latestMendeleySync.created_at)} · {syncStatusLabel(syncDiagnostics.latestMendeleySync.status)}
                    </span>
                  ) : (
                    <span>最近 Mendeley 云端同步：暂无</span>
                  )}
                </div>
                {syncDiagnostics.fileHealth && (
                  <div className="diagnostic-health-metrics">
                    <span>
                      <strong>{syncDiagnostics.fileHealth.counts.papersWithAvailableFiles}</strong>
                      可阅读
                    </span>
                    <span>
                      <strong>{syncDiagnostics.fileHealth.counts.papersWithoutFiles}</strong>
                      无 PDF
                    </span>
                    <span>
                      <strong>{syncDiagnostics.fileHealth.counts.papersWithRemoteFiles}</strong>
                      云端未下载
                    </span>
                    <span className={syncDiagnostics.fileHealth.counts.papersWithMissingFiles > 0 ? "danger" : ""}>
                      <strong>{syncDiagnostics.fileHealth.counts.papersWithMissingFiles}</strong>
                      文件丢失
                    </span>
                    <span>
                      <strong>{syncDiagnostics.fileHealth.counts.totalPapers}</strong>
                      全部文献
                    </span>
                  </div>
                )}
                {syncDiagnostics.fileHealth &&
                  (syncDiagnostics.fileHealth.samples.withoutFiles.length > 0 ||
                    syncDiagnostics.fileHealth.samples.remoteFiles.length > 0 ||
                    syncDiagnostics.fileHealth.samples.missingFiles.length > 0) && (
                    <div className="diagnostic-samples">
                      {syncDiagnostics.fileHealth.samples.withoutFiles.length > 0 && (
                        <div>
                          <strong>无 PDF 样例</strong>
                          <span>{syncDiagnostics.fileHealth.samples.withoutFiles.map((paper) => paper.title).join("；")}</span>
                        </div>
                      )}
                      {syncDiagnostics.fileHealth.samples.remoteFiles.length > 0 && (
                        <div>
                          <strong>云端未下载样例</strong>
                          <span>{syncDiagnostics.fileHealth.samples.remoteFiles.map((paper) => paper.title).join("；")}</span>
                        </div>
                      )}
                      {syncDiagnostics.fileHealth.samples.missingFiles.length > 0 && (
                        <div>
                          <strong>文件丢失样例</strong>
                          <span>{syncDiagnostics.fileHealth.samples.missingFiles.map((paper) => paper.title).join("；")}</span>
                        </div>
                      )}
                    </div>
                  )}
                <div className="diagnostic-check-list">
                  {syncDiagnostics.checks.map((check) => (
                    <article className={`diagnostic-check ${diagnosticStatusClass(check.status)}`} key={check.key}>
                      <div>
                        <strong>{check.label}</strong>
                        <span>{check.detail}</span>
                      </div>
                      <small>{diagnosticStatusLabel(check.status)}</small>
                    </article>
                  ))}
                </div>
                  </div>
                )}
                <div className="settings-section wide-field sync-history-section">
              <div className="sync-history-heading">
                <h3>最近同步记录</h3>
                <button type="button" className="icon-button" onClick={refreshSyncHistory} title="刷新同步记录">
                  <RefreshCw size={14} />
                </button>
              </div>
              {syncHistory.length === 0 ? (
                <p>还没有同步记录。完成一次 Zotero 或 Mendeley 同步后会显示在这里。</p>
              ) : (
                <div className="sync-history-list">
                  {syncHistory.map((run) => (
                    <article className="sync-history-item" key={run.id}>
                      <div className="sync-history-main">
                        <strong>
                          {sourceLabel(run.source)} · {syncActionLabel(run.action)}
                        </strong>
                        <span>
                          {formatDateTime(run.created_at)} · {syncStatusLabel(run.status)}
                        </span>
                      </div>
                      <p>{syncHistorySummary(run)}</p>
                      {run.message && <span className="sync-history-message">{run.message}</span>}
                    </article>
                  ))}
                </div>
              )}
                </div>
                <div className="settings-section settings-group-heading settings-subsection-heading wide-field" data-tour-id="settings-ui">
	              <h3>界面偏好</h3>
	              <p>调整工作台字体、字号、控件密度和整体色彩风格。保存后立即生效。</p>
                  <button className="secondary-action settings-onboarding-replay" type="button" onClick={replayOnboardingFromSettings}>
                    <Sparkles size={15} />
                    重新播放新手指引
                  </button>
	                </div>
                <div className="workspace-mode-settings wide-field">
                  <div>
                    <strong>工作模式</strong>
                    <span>切换不会删除数据，基础阅读模式只会停止加载和维护知识库能力。</span>
                  </div>
                  <div className="workspace-mode-segmented" role="radiogroup" aria-label="工作模式">
                    <button
                      type="button"
                      role="radio"
                      aria-checked={(settings.workspaceMode ?? "knowledge") === "reading"}
                      className={(settings.workspaceMode ?? "knowledge") === "reading" ? "selected" : ""}
                      onClick={() => setSettings({ ...settings, workspaceMode: "reading" })}
                    >
                      基础阅读
                      <small>发现、管理、阅读、批注、翻译、单篇问答、报告</small>
                    </button>
                    <button
                      type="button"
                      role="radio"
                      aria-checked={(settings.workspaceMode ?? "knowledge") === "knowledge"}
                      className={(settings.workspaceMode ?? "knowledge") === "knowledge" ? "selected" : ""}
                      onClick={() => setSettings({ ...settings, workspaceMode: "knowledge" })}
                    >
                      知识库研究
                      <small>额外启用知识块、Embedding、跨文献检索和研究问答</small>
                    </button>
                  </div>
                </div>
                <div className="knowledge-data-settings wide-field">
                  <div>
                    <strong>知识库数据</strong>
                    <span>基础模式会保留这些数据，切回知识库模式后可继续使用。</span>
                  </div>
                  <div className="knowledge-data-metrics">
                    <span><strong>{knowledgeDataSummary?.chunks ?? 0}</strong>知识块</span>
                    <span><strong>{knowledgeDataSummary?.vectors ?? 0}</strong>向量</span>
                    <span><strong>{knowledgeDataSummary?.failedVectors ?? 0}</strong>失败向量</span>
                    <span><strong>{knowledgeDataSummary?.coveredPapers ?? 0}</strong>覆盖论文</span>
                  </div>
                  <button className="text-button danger" type="button" disabled={knowledgeDataClearing || !knowledgeDataSummary?.chunks} onClick={() => void clearKnowledgeData()}>
                    {knowledgeDataClearing ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />}
                    清理知识库索引
                  </button>
                </div>
                <label>
              字体风格
              <select value={settings.uiFontFamily ?? "system"} onChange={(event) => setSettings({ ...settings, uiFontFamily: event.target.value as Settings["uiFontFamily"] })}>
                <option value="system">系统默认</option>
                <option value="modern">现代无衬线</option>
                <option value="reading">长文阅读</option>
                <option value="serif">学术衬线</option>
              </select>
                </label>
                <label>
              界面字号
              <select value={settings.uiFontScale ?? "normal"} onChange={(event) => setSettings({ ...settings, uiFontScale: event.target.value as Settings["uiFontScale"] })}>
                <option value="xsmall">超小</option>
                <option value="small">小号</option>
                <option value="normal">标准</option>
                <option value="medium">稍大</option>
                <option value="large">偏大</option>
                <option value="xlarge">大号</option>
                <option value="xxlarge">特大</option>
              </select>
                </label>
                <label>
              控件密度
              <select value={settings.uiDensity ?? "cozy"} onChange={(event) => setSettings({ ...settings, uiDensity: event.target.value as Settings["uiDensity"] })}>
                <option value="compact">紧凑</option>
                <option value="cozy">平衡</option>
                <option value="comfortable">舒展</option>
              </select>
                </label>
                <label>
              色彩风格
              <select value={settings.uiTheme ?? "jade"} onChange={(event) => setSettings({ ...settings, uiTheme: event.target.value as Settings["uiTheme"] })}>
                <option value="jade">青玉绿</option>
                <option value="graphite">石墨灰</option>
                <option value="indigo">靛蓝</option>
                <option value="warm">暖纸张</option>
              </select>
                </label>
		                <div className="settings-section settings-group-heading settings-category-heading wide-field" data-tour-id="settings-ai" ref={(element) => { sectionRefs.current.ai = element; }}>
              <h3>AI 服务与多模型路由</h3>
                </div>
                <ProviderHubPanel setMessage={setMessage} />
                <label>
              默认翻译语言
              <input value={settings.defaultLanguage ?? ""} onChange={(event) => setSettings({ ...settings, defaultLanguage: event.target.value })} />
                </label>
		                {(settings.workspaceMode ?? "knowledge") === "knowledge" && <>
		                <div className="settings-section settings-group-heading settings-subsection-heading wide-field" data-tour-id="settings-embedding">
	              <h3>Embedding / 语义索引设置</h3>
	              <p>用于语义检索和 RAG。点击“生成/更新”时会调用当前配置的服务生成向量；选择“本地服务”可离线生成轻量索引。</p>
                </div>
                <label>
              Embedding 接口
              <select
                value={settings.embeddingProvider ?? "openai_compatible"}
                onChange={(event) => setSettings({ ...settings, embeddingProvider: event.target.value as Settings["embeddingProvider"] })}
              >
                <option value="openai_compatible">OpenAI-compatible / API 中转</option>
                <option value="ollama">Ollama</option>
                <option value="local">本地轻量索引（离线）</option>
                <option value="disabled">暂不启用</option>
              </select>
                </label>
                <label>
              Embedding Base URL
              <input
                value={settings.embeddingBaseUrl ?? ""}
                placeholder="https://api.example.com/v1"
                onChange={(event) => setSettings({ ...settings, embeddingBaseUrl: event.target.value })}
              />
                </label>
                <label>
              Embedding API key
              <input
                type="password"
                placeholder={settings.embeddingApiKeySet ? "已保存，留空则不修改" : "API 中转或云模型需要时填写"}
                value={settings.embeddingApiKey ?? ""}
                onChange={(event) => setSettings({ ...settings, embeddingApiKey: event.target.value })}
              />
                </label>
                <label>
              Embedding 模型
              <input
                value={settings.embeddingModel ?? ""}
                placeholder="text-embedding-3-small / bge-m3 / nomic-embed-text"
                onChange={(event) => setSettings({ ...settings, embeddingModel: event.target.value })}
              />
                </label>
                <label>
              向量维度
              <input
                type="number"
                min={1}
                max={100000}
                value={settings.embeddingDimension ?? 1536}
                onChange={(event) => setSettings({ ...settings, embeddingDimension: Number(event.target.value) || 1536 })}
              />
                </label>
                <label>
              Embedding 路径
              <input
                value={settings.embeddingPath ?? "/embeddings"}
                placeholder="/embeddings"
                onChange={(event) => setSettings({ ...settings, embeddingPath: event.target.value })}
              />
            </label>
            <label>
              批处理数量
              <input
                type="number"
                min={1}
                max={256}
                value={settings.embeddingBatchSize ?? 32}
                onChange={(event) => setSettings({ ...settings, embeddingBatchSize: Number(event.target.value) || 32 })}
              />
                </label>
                <div className="embedding-status-panel wide-field">
		              <div>
		                <strong>
		                  {embeddingDraftDiffersFromSaved
		                    ? embeddingDraftTestPassed
		                      ? "当前配置测试通过，等待保存"
		                      : "当前 Embedding 配置尚未保存"
		                    : embeddingStatus
		                    ? knowledgeEmbeddingStatusLabel(embeddingStatus)
		                    : "语义索引：尚未加载"}
		                </strong>
		                <span
		                  className={
		                    embeddingDraftDiffersFromSaved
		                      ? "embedding-configuration-notice"
		                      : embeddingStatus?.configurationError
		                      ? "embedding-configuration-error"
		                      : undefined
		                  }
		                >
		                  {embeddingDraftDiffersFromSaved
		                    ? embeddingDraftTestPassed
			                      ? `${embeddingTest?.model ?? settings.embeddingModel ?? "Embedding"} 已测试通过，点击“保存并生成”即可应用配置并建立新索引。`
		                      : "这里展示的是尚未保存的表单配置；测试可直接使用草稿，索引生成前会先自动保存。"
		                    : embeddingStatus?.configurationError
		                    ? embeddingStatus.configurationError
		                    : embeddingStatus
	                    ? `${embeddingStatus.provider} / ${embeddingStatus.model || "未填写模型"} · ${embeddingStatus.dimension} 维 · 失败 ${embeddingStatus.failed} · 过期 ${embeddingStatus.staleEmbeddings}`
	                    : "保存配置后可在这里查看知识块向量索引覆盖情况。"}
                </span>
              </div>
              <div className="embedding-status-actions">
                <button className="text-button" type="button" onClick={testEmbeddingConnection} disabled={embeddingTesting}>
                  {embeddingTesting ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />}
                  测试 Embedding
                </button>
                <button className="text-button" type="button" onClick={refreshEmbeddingStatus}>
                  <RefreshCw size={14} />
                  刷新状态
                </button>
	                <button
		                  className="secondary-action"
		                  type="button"
		                  onClick={rebuildEmbeddingIndex}
		                  disabled={embeddingRebuilding || Boolean(embeddingDraftConfigurationError)}
		                  title={embeddingDraftConfigurationError || (embeddingDraftDiffersFromSaved ? "保存当前配置并生成语义索引" : "生成或更新语义索引")}
		                >
	                  {embeddingRebuilding ? <Loader2 size={14} className="spin" /> : <Sparkles size={14} />}
	                  {embeddingDraftDiffersFromSaved ? "保存并生成" : "生成/更新"}
	                </button>
              </div>
                </div>
                {!embeddingDraftDiffersFromSaved && embeddingStatus?.failedSamples && embeddingStatus.failedSamples.length > 0 && (
                  <div className="embedding-failure-list wide-field">
                <strong>最近索引失败样例</strong>
                {embeddingStatus.failedSamples.map((sample) => (
                  <article key={sample.chunkId}>
                    <span>
                      {sample.paperTitle} · {sample.title || sample.sourceType || "知识块"}
                    </span>
                    <small>{sample.error}</small>
                  </article>
                ))}
                  </div>
                )}
                {embeddingTest && (
                  <div className={`llm-test-result wide-field ${embeddingTest.ok ? (embeddingTest.dimensionMatched === false ? "warning" : "ok") : "error"}`}>
                <div className="llm-test-heading">
                  {embeddingTest.ok ? <CheckCircle2 size={16} /> : <X size={16} />}
                  <strong>{embeddingTest.ok ? (embeddingTest.dimensionMatched === false ? "Embedding 测试通过，维度需调整" : "Embedding 测试通过") : "Embedding 测试失败"}</strong>
                  <span>{embeddingTest.elapsedMs > 0 ? `${embeddingTest.elapsedMs} ms` : "未完成请求"}</span>
                </div>
                <p>{embeddingTest.message}</p>
                <div className="llm-test-meta">
                  {embeddingTest.provider && <span>接口：{embeddingTest.provider}</span>}
                  {embeddingTest.model && <span>模型：{embeddingTest.model}</span>}
                  {embeddingTest.dimension && <span>实际维度：{embeddingTest.dimension}</span>}
                  {embeddingTest.configuredDimension && <span>配置维度：{embeddingTest.configuredDimension}</span>}
                </div>
                {embeddingTest.ok && embeddingTest.dimensionMatched === false && embeddingTest.dimension && (
                  <div className="llm-test-actions">
                    <button
                      className="secondary-action"
                      type="button"
                      onClick={() => setSettings({ ...settings, embeddingDimension: embeddingTest.dimension })}
                    >
                      套用实际维度
                    </button>
                  </div>
                )}
                  </div>
                )}
                </>}
              </div>
            </div>
          </div>
        )}
        <footer className="settings-footer">
          <div className="settings-footer-meta">
            <span>{isDirty ? "有未保存更改" : "当前已保存"}</span>
            <small>关闭时会提醒，避免误操作丢失修改。</small>
          </div>
          <button onClick={() => void save(false)} disabled={isSaveDisabled}>
            {saving ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
            {saving ? "正在保存" : "保存设置"}
          </button>
        </footer>
      </div>
      {exitConfirmOpen && (
        <div className="settings-exit-confirm-layer" onClick={(event) => event.stopPropagation()}>
          <section className="settings-exit-confirm" role="alertdialog" aria-modal="true" aria-labelledby="settings-exit-title">
            <div>
              <span>未保存更改</span>
              <h3 id="settings-exit-title">保存更改后退出？</h3>
              <p>当前设置尚未保存。你可以保存并退出、放弃更改，或者返回继续编辑。</p>
            </div>
            <div className="settings-exit-confirm-actions">
              <button type="button" className="text-button" onClick={() => setExitConfirmOpen(false)} disabled={saving}>
                继续编辑
              </button>
              <button type="button" className="secondary-action" onClick={onClose} disabled={saving}>
                不保存退出
              </button>
              <button type="button" className="primary-action" onClick={() => void save(true)} disabled={saving}>
                {saving ? <Loader2 size={15} className="spin" /> : <Save size={15} />}
                {saving ? "正在保存" : "保存设置"}
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
