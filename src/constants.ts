import type { Settings } from "./types";
import type { OnboardingStep, WorkspaceTab } from "./ui-types";

export const emptySettings: Settings = {
  provider: "openai_compatible",
  baseUrl: "https://api.openai.com/v1",
  model: "gpt-4.1-mini",
  ollamaUrl: "http://127.0.0.1:11434",
  ollamaModel: "llama3.1",
  defaultLanguage: "中文",
  uiFontFamily: "system",
  uiFontScale: "small",
  uiDensity: "compact",
  uiTheme: "jade",
  embeddingProvider: "openai_compatible",
  embeddingBaseUrl: "",
  embeddingModel: "text-embedding-3-small",
  embeddingDimension: 1536,
  embeddingPath: "/embeddings",
  embeddingBatchSize: 32,
  embeddingQueryInstruction: "",
  embeddingAutoIndex: "local_only",
  rerankerEnabled: false,
  rerankerBaseUrl: "",
  rerankerModel: "",
  rerankerPath: "/rerank",
  rerankerTopN: 8
};

export const UI_FONT_SCALE: Record<NonNullable<Settings["uiFontScale"]>, string> = {
  xsmall: "0.88",
  small: "0.92",
  normal: "1",
  medium: "1.04",
  large: "1.08",
  xlarge: "1.14",
  xxlarge: "1.2"
};

// 荧光高亮色板：按常用荧光笔配色，保证在 PDF 页面上醒目且适合半透明叠色。
export const ANNOTATION_COLORS = ["#FFF200", "#66FF00", "#FF2E92", "#00E5FF", "#FF8A00"];

export const READ_STATUS_OPTIONS = [
  { value: "unread", label: "待读" },
  { value: "skimming", label: "略读" },
  { value: "reading", label: "精读中" },
  { value: "read", label: "已读" },
  { value: "reported", label: "已写报告" }
];

export const ARXIV_CATEGORY_OPTIONS = [
  { value: "", label: "全部 arXiv 分类" },
  { value: "cs.CL", label: "cs.CL 语言处理" },
  { value: "cs.AI", label: "cs.AI 人工智能" },
  { value: "cs.LG", label: "cs.LG 机器学习" },
  { value: "cs.CV", label: "cs.CV 计算机视觉" },
  { value: "cs.RO", label: "cs.RO 机器人" },
  { value: "cs.HC", label: "cs.HC 人机交互" },
  { value: "stat.ML", label: "stat.ML 统计机器学习" },
  { value: "eess.IV", label: "eess.IV 图像视频" },
  { value: "math.OC", label: "math.OC 优化控制" }
];

export const LIBRARY_TAB: WorkspaceTab = { kind: "library", id: "library", title: "文献库" };
export const DISCOVERY_TAB: WorkspaceTab = { kind: "discovery", id: "discovery", title: "发现" };
export const WORKSPACE_SESSION_KEY = "paper-agent.workspaceSession";
export const QA_HISTORY_KEY_PREFIX = "paper-agent.qaHistory.";
export const KNOWLEDGE_QA_HISTORY_KEY = "paper-agent.knowledgeQaHistory";
export const ONBOARDING_STATUS_KEY = "paper-agent.onboarding.v1.status";
export const ONBOARDING_READER_PENDING_KEY = "paper-agent.onboarding.v1.readerPending";
export const KNOWLEDGE_QA_PROGRESS_STEPS = [
  { label: "准备问题", detail: "确定问题、来源范围和知识块类型。" },
  { label: "读取索引状态", detail: "检查知识块数量、覆盖论文和语义索引状态。" },
  { label: "混合召回证据", detail: "用关键词和语义线索从全库知识块中筛选候选证据。" },
  { label: "组织上下文", detail: "压缩证据、整理引用，并构造给模型的提示词。" },
  { label: "调用 AI 回答", detail: "模型正在根据召回证据生成回答。" },
  { label: "整理结果", detail: "写入问答历史，更新证据列表和引用信息。" }
];
export const TOAST_AUTO_DISMISS_MS = 4500;
export const TOAST_PROGRESS_DONE_DISMISS_MS = 3800;
export const MENDELEY_DEVELOPER_APPS_URL = "https://dev.mendeley.com/myapps.html";
export const DEFAULT_MENDELEY_REDIRECT_URI = "http://127.0.0.1:8765/mendeley/oauth/callback";

export const BRIEF_ONBOARDING_STEPS: OnboardingStep[] = [
  {
    id: "brief-sidebar",
    title: "先认识工作台",
    body: "顶部导航栏左侧可以随时切换「文献库」和「发现」，打开过的论文会以标签页保留，右上角可随时呼出「AI 助手」或打开「设置」。",
    targetId: "app-chrome-nav",
    placement: "bottom"
  },
  {
    id: "brief-add-literature",
    title: "从这里添加文献",
    body: "添加文献支持本地 PDF、链接/DOI/arXiv、BibTeX/RIS 元数据，也能同步 Zotero、Mendeley 本地缓存和 Mendeley 云端库。",
    targetId: "library-add",
    placement: "bottom",
    requiresTab: "library"
  },
  {
    id: "brief-paper-list",
    title: "文献列表是日常入口",
    body: "每张卡片可以打开论文，查看 PDF 状态和批注数量，也可以下载云端 PDF 或从本地库删除。",
    targetId: "library-results",
    placement: "top",
    requiresTab: "library"
  },
  {
    id: "brief-filters",
    title: "检索、集合与标签筛选",
    body: "这里支持搜索标题、作者、摘要、PDF 全文与批注，也可按文件状态、来源、阅读状态、年份、集合和标签快速筛选。",
    targetId: "library-filters",
    placement: "bottom",
    requiresTab: "library"
  },
  {
    id: "brief-agent",
    title: "随时呼出 AI 助手",
    body: "点击右上角「AI 助手」按钮或按 Cmd/Ctrl + J，即可围绕当前论文、某个集合/标签或整个文献库提问与对比。",
    targetId: "chrome-agent",
    placement: "bottom"
  },
  {
    id: "brief-reader-toolbar",
    title: "阅读器的主操作区",
    body: "打开论文后，这里会显示 PDF 翻页、页码、正文搜索、缩放视图、解析和下载。如果当前还没有论文，导入并打开一篇后可以继续体验这些功能。",
    targetId: "reader-toolbar",
    placement: "bottom",
    requiresTab: "paper",
    requiresPaper: true
  },
  {
    id: "brief-reader-assistant",
    title: "右侧论文信息与批注",
    body: "右侧面板集中管理论文元数据与本地批注；在 PDF 中划选文本后可以一键翻译、保存高亮批注，或直接发送给 AI 助手追问。",
    targetId: "reader-assistant",
    placement: "left",
    requiresTab: "paper",
    requiresPaper: true
  },
  {
    id: "brief-settings",
    title: "设置里完成基础配置",
    body: "设置中可以配置工作模式、Zotero/Mendeley 同步、Mendeley OAuth、AI 模型路由、Embedding 语义索引和界面偏好；之后也能在这里重新播放新手指引。",
    targetId: "settings-modal",
    placement: "center",
    requiresSettings: true
  },
  {
    id: "brief-finish",
    title: "可以开始使用了",
    body: "建议先导入一篇 PDF，打开阅读器试试划词翻译、批注和 AI 助手伴读。需要再看一遍时，到设置的界面偏好区域重新播放新手指引。",
    placement: "center"
  }
];

export const DETAILED_ONBOARDING_STEPS: OnboardingStep[] = [
  {
    id: "detailed-workspace",
    title: "工作台整体结构",
    body: "顶部是主导航与论文标签页，「文献库」和「发现」固定保留，打开过的论文会以独立标签停留，右上角可随时打开「AI 助手」与「设置」。",
    targetId: "workspace-shell",
    placement: "bottom"
  },
  {
    id: "detailed-library-stats",
    title: "文献库首页统计",
    body: "这里展示当前筛选结果、可阅读 PDF、批注数量，以及库质量诊断，能快速判断哪些论文可以直接阅读、哪些还需要下载或重新关联文件。",
    targetId: "library-hero",
    placement: "bottom",
    requiresTab: "library"
  },
  {
    id: "detailed-add-literature",
    title: "多种文献导入方式",
    body: "添加入口支持 PDF、链接/DOI/arXiv、BibTeX/RIS，也支持 Zotero、Mendeley 本地和 Mendeley 云端同步。Mendeley 云端 PDF 可稍后在卡片或阅读页下载。",
    targetId: "library-add",
    placement: "bottom",
    requiresTab: "library"
  },
  {
    id: "detailed-file-health",
    title: "文件健康状态",
    body: "库质量把论文分成可阅读、云端未下载、无 PDF、文件丢失等状态。遇到云端未下载或文件丢失时，优先从这里定位问题。",
    targetId: "library-health",
    placement: "bottom",
    requiresTab: "library"
  },
  {
    id: "detailed-library-filters",
    title: "全文检索与集合/标签筛选",
    body: "搜索框支持跨标题、摘要、PDF 全文和批注检索；展开更多筛选后可按集合或标签归拢文献，筛选状态也会自动同步给 AI 助手。",
    targetId: "library-filters",
    placement: "bottom",
    requiresTab: "library"
  },
  {
    id: "detailed-paper-cards",
    title: "文献卡片操作",
    body: "文献卡片可以打开论文、查看文件状态、下载 Mendeley 云端 PDF，也能删除本平台中的本地记录。",
    targetId: "library-results",
    placement: "top",
    requiresTab: "library"
  },
  {
    id: "detailed-discovery-search",
    title: "外部文献发现",
    body: "发现页可以从 arXiv、OpenAlex、Semantic Scholar 和 Crossref 检索候选论文。arXiv 结果会展示 comment，方便判断录用、版本和备注信息。",
    targetId: "discovery-search",
    placement: "bottom",
    requiresTab: "discovery"
  },
  {
    id: "detailed-discovery-pool",
    title: "研究方向和候选池",
    body: "可以把检索条件保存为研究方向，定期刷新最新候选；候选池支持收藏、忽略、批量导入、导入 PDF 和导出 Markdown/CSV。",
    targetId: "discovery-profile",
    placement: "bottom",
    requiresTab: "discovery"
  },
  {
    id: "detailed-agent",
    title: "AI 研究助手",
    body: "点击顶部「AI 助手」即可呼出助手面板。它会在后台自动维护和检索本地知识库，支持跨论文对比综述、按集合/标签问答与单篇精读。",
    targetId: "chrome-agent",
    placement: "bottom"
  },
  {
    id: "detailed-settings-basic",
    title: "基础设置和同步",
    body: "基础设置里配置 Zotero、Mendeley 本地缓存、Mendeley 官方库 OAuth、同步诊断和同步记录。OAuth 区块里有注册应用和授权步骤。",
    targetId: "settings-basic",
    placement: "right",
    requiresSettings: true
  },
  {
    id: "detailed-settings-ai",
    title: "AI 服务与模型路由",
    body: "AI 服务页用于配置多渠道模型池、自动路由策略和默认翻译语言。配置后可一键测试连接。",
    targetId: "settings-ai",
    placement: "right",
    requiresSettings: true
  },
  {
    id: "detailed-settings-embedding",
    title: "Embedding 和语义索引",
    body: "Embedding 设置用于后台语义检索召回。保存配置后可测试维度或更新语义索引；平时 AI 助手也会按需自动同步新增内容。",
    targetId: "settings-embedding",
    placement: "right",
    requiresSettings: true
  },
  {
    id: "detailed-reader-nav",
    title: "阅读器左侧导航",
    body: "打开论文后，左侧导航提供页面、缩略图、目录、书签、正文搜索和批注入口。它用于快速回到某一页、某条批注或某个检索命中。",
    targetId: "reader-nav",
    placement: "right",
    requiresTab: "paper",
    requiresPaper: true
  },
  {
    id: "detailed-reader-toolbar",
    title: "PDF 工具栏",
    body: "工具栏包含翻页、页码、阅读状态、正文搜索、缩放/布局、重新解析 PDF、下载云端 PDF 和切换附件等操作。",
    targetId: "reader-toolbar",
    placement: "bottom",
    requiresTab: "paper",
    requiresPaper: true
  },
  {
    id: "detailed-reader-detail",
    title: "论文信息和批注",
    body: "右侧面板可以编辑元数据、补全空字段、从 PDF 识别标题，以及定位、编辑和删除本地批注。",
    targetId: "reader-metadata",
    placement: "left",
    requiresTab: "paper",
    requiresPaper: true
  }
];

export const PDF_ZOOM_OPTIONS = [
  { value: "auto", label: "自动缩放" },
  { value: "actual", label: "实际大小" },
  { value: "fit-page", label: "适合页面" },
  { value: "fit-width", label: "适合页宽" },
  { value: "0.5", label: "50%" },
  { value: "0.75", label: "75%" },
  { value: "1", label: "100%" },
  { value: "1.25", label: "125%" },
  { value: "1.5", label: "150%" },
  { value: "2", label: "200%" },
  { value: "3", label: "300%" },
  { value: "4", label: "400%" }
] as const;
