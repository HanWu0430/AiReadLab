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

const discoveryEntry: OnboardingStep = {
  id: "discover",
  title: "从「发现」找第一篇论文",
  body: "还没有论文时，打开「发现」搜索学术网站。导入的论文会保存在「文献库」，打开后各有一个阅读标签页。",
  requiresTab: "library",
  targetId: "chrome-discovery"
};

const quickSearch: OnboardingStep = {
  id: "search",
  title: "按关键词检索，连同 PDF 导入",
  body: "在「快速临时检索」输入标题或关键词，点击「检索候选」。勾选「只看可下载 PDF」，在结果中选「导入+PDF」就能开始阅读。",
  requiresTab: "discovery",
  targetId: "discovery-search",
  preview: "import"
};

const addLiterature: OnboardingStep = {
  id: "add",
  title: "已有文献可以直接导入",
  body: "在「添加文献」里选本地 PDF，或粘贴 DOI、arXiv 编号或论文链接。已有文献清单可以用 BibTeX、RIS 或 CSL JSON 批量导入。",
  requiresTab: "library",
  targetId: "library-add"
};

const aiService: OnboardingStep = {
  id: "ai-service",
  title: "在「设置 → AI 服务」接入模型",
  body: "选快捷模板或「新增渠道」，填写服务地址、默认模型和所需的 API Key，也可以接入本地 Ollama。保存渠道后用「全渠道测活」验证连接。关闭设置后继续指引。",
  requiresSettings: true,
  targetId: "settings-ai"
};

const aiSearch: OnboardingStep = {
  id: "ai-search",
  title: "让 AI 帮你扩展检索词",
  body: "在「发现 → AI 文献检索」试试问「近三年有哪些论文研究长文档问答？选出 10 篇」。AI 会扩展英文检索词、去重、评分，并生成文献表。",
  requiresTab: "discovery",
  targetId: "discovery-ai",
  placement: "right"
};

const openPaperStep: OnboardingStep = {
  id: "open-paper",
  title: "打开一篇论文，跟着原文操作",
  body: "单击条目预览摘要，双击或点「打开阅读」进入阅读器。只有题录时，可以在阅读器的文件菜单里关联 PDF。",
  requiresTab: "library",
  targetId: "library-open",
  placement: "left"
};

const readerToolbar: OnboardingStep = {
  id: "reader-toolbar",
  title: "按页码或关键词定位原文",
  body: "输入页码直接跳转，在搜索框查找正文。用视图菜单调整缩放和纸张主题，也可以切换双页或专注阅读。文件菜单可切换附件、关联或重新解析 PDF。",
  requiresTab: "paper",
  targetId: "reader-toolbar"
};

const selection: OnboardingStep = {
  id: "reader-selection",
  title: "划选文字，翻译或保存批注",
  body: "在 PDF 上拖选一句话，点色块高亮，点「翻译」查看流式译文。选「翻译并保存」可把原文和译文一起放进「批注与笔记」。",
  requiresTab: "paper",
  targetId: "reader-pdf-column",
  placement: "right",
  preview: "selection"
};

const paperAgent: OnboardingStep = {
  id: "reader-agent",
  title: "让 AI 带着页码解释论文",
  body: "点「AI 助手」或按 ⌘ / Ctrl + J。核对输入框上方的页码和选文，直接追问，或输入 /digest 看速览、/deepread 拆解实验。点击回答中的页码引用回到原文。",
  requiresTab: "paper",
  requiresAgent: true,
  targetId: "agent-composer",
  placement: "right",
  preview: "ask"
};

const report: OnboardingStep = {
  id: "reader-report",
  title: "把阅读笔记整理成报告",
  body: "输入 /notes 按主题整理批注，再请助手写成阅读报告草稿。在「确认执行」下，核对写入建议后再确认。想重看指引，去「设置 → 基础设置 → 界面偏好」。",
  requiresTab: "paper",
  requiresAgent: true,
  targetId: "agent-composer",
  placement: "right",
  preview: "report"
};

export const BRIEF_ONBOARDING_STEPS: OnboardingStep[] = [
  discoveryEntry,
  quickSearch,
  addLiterature,
  aiService,
  aiSearch,
  openPaperStep,
  readerToolbar,
  selection,
  paperAgent,
  report
];

export const DETAILED_ONBOARDING_STEPS: OnboardingStep[] = [
  discoveryEntry,
  {
    ...quickSearch,
    title: "在四个学术来源中找论文",
    body: "输入标题或关键词，选择 arXiv、OpenAlex、Semantic Scholar、Crossref 或全部来源。可限定年份或 arXiv 分类，再点「检索候选」。",
    preview: undefined
  },
  {
    id: "import-results",
    title: "筛选能直接阅读全文的结果",
    body: "勾选「只看可下载 PDF」和「隐藏已在库中」。用「导入+PDF」下载全文，或选「导入元数据」先收下题录。勾选多篇可批量导入。",
    requiresTab: "discovery",
    targetId: "discovery-filters",
    preview: "import"
  },
  {
    id: "subscriptions",
    title: "订阅检索条件，持续跟进新论文",
    body: "在检索页点「订阅此检索条件」，给方向起个名字。回到「方向订阅追更」刷新候选池，收藏想读的论文、忽略无关条目，也能导出 Markdown 或 CSV。",
    requiresTab: "discovery",
    targetId: "discovery-profile"
  },
  addLiterature,
  {
    id: "organize",
    title: "用集合和标签整理文献",
    body: "在顶部搜索标题、作者或摘要。左侧按附件状态找出缺失的 PDF，按集合或标签缩小范围。多选文献可批量归类、改阅读进度或补全元数据。",
    requiresTab: "library",
    targetId: "library-filters",
    placement: "right"
  },
  {
    id: "settings-entry",
    title: "从右上角进入设置",
    body: "「基础设置」管理已有文献库和界面偏好。「AI 服务」管理翻译、助手和语义检索使用的模型。",
    targetId: "chrome-settings"
  },
  {
    id: "sync",
    title: "接入 Zotero 或 Mendeley",
    body: "填写 Zotero 数据库或 Mendeley 本地缓存路径。同步 Mendeley 云端库时，先按 OAuth 指引填写凭据并授权。同步后可在这里查看诊断和历史记录。",
    requiresSettings: true,
    targetId: "settings-basic"
  },
  {
    id: "preferences",
    title: "调整界面，随时重看指引",
    body: "在「界面偏好」选择字体、字号、控件密度和配色，再点「保存设置」。这里也能查看本地知识库的索引覆盖情况，或重新播放任一版指引。",
    requiresSettings: true,
    targetId: "settings-ui"
  },
  aiService,
  {
    id: "routing",
    title: "按任务自动选模型",
    body: "把轻量查询交给极速档，日常问答交给主力档，复杂对比交给强推理档，也可在「划词翻译模型」单独指定翻译渠道与模型。需要时加备用模型，点击「保存路由与回退配置」。对话时选 Auto 或手动指定模型。",
    requiresSettings: true,
    targetId: "settings-routing"
  },
  {
    id: "language",
    title: "设置划词翻译的目标语言",
    body: "在「默认翻译语言」填入你想读的语言，例如「简体中文」，再点底部「保存设置」。之后划选 PDF 文字即可直接翻译。",
    requiresSettings: true,
    targetId: "settings-language"
  },
  {
    id: "embedding",
    title: "需要语义检索时再配置 Embedding",
    body: "关键词检索可以直接用。要找措辞不同、含义相近的段落，选本地或远程向量服务，测试模型和维度，设置自动更新策略，再保存并生成索引。",
    requiresSettings: true,
    targetId: "settings-embedding"
  },
  {
    id: "reranker",
    title: "可选的检索精排",
    body: "当候选段落很多时，Reranker 会按问题相关性重新排序。填写精排服务和模型，设置保留条数，测试通过后保存。初次使用可以先跳过这项配置。",
    requiresSettings: true,
    targetId: "settings-reranker"
  },
  aiSearch,
  {
    id: "paper-table",
    title: "在文献表里筛选和导出",
    body: "查看每篇论文的相关性理由，在表内搜索或只看高度相关的结果。将选中的论文导入文献库，也可以导出 BibTeX、CSV 或 Markdown 阅读清单。",
    requiresTab: "discovery",
    targetId: "discovery-table",
    placement: "left"
  },
  {
    id: "library-agent",
    title: "从文献库发起跨论文对比",
    body: "先在文献库选集合或标签，再打开「AI 助手」。新建会话可单独保留这次调研。输入 /compare 对比库内论文，输入 /scout 继续找外部文献。",
    requiresTab: "library",
    targetId: "chrome-agent"
  },
  {
    id: "compare",
    title: "限定范围，核对每条证据",
    body: "发送前检查输入框上方的集合、标签和搜索词。助手会检索相关论文、批注和报告。点带页码的引用，回到对应论文核对实验条件。",
    requiresTab: "library",
    requiresAgent: true,
    targetId: "agent-composer",
    placement: "left",
    preview: "compare"
  },
  {
    id: "skills",
    title: "管理 Skill 和执行权限",
    body: "在输入框键入 / 查看当前会话可用的 Skill。「助手设置」可管理自定义 Skill、切换停靠方式和执行审批模式。带脚本的 Skill 需要先审核源码并信任。",
    requiresTab: "library",
    requiresAgent: true,
    targetId: "agent-settings"
  },
  openPaperStep,
  readerToolbar,
  {
    id: "reader-nav",
    title: "用目录、缩略图和书签往返",
    body: "展开「目录」切换章节、缩略图、页码和书签。遇到可跳转的 PDF 引用，悬停预览目标，点击跳转后可返回原阅读位置。",
    requiresTab: "paper",
    targetId: "reader-nav-panel",
    placement: "right"
  },
  {
    id: "reader-detail",
    title: "校对题录和论文信息",
    body: "在右侧「文献信息」核对作者、年份、DOI 和摘要。可以从 PDF 识别标题，自动补全空字段，再手动校对并保存。",
    requiresTab: "paper",
    targetId: "reader-assistant-tabs",
    placement: "left"
  },
  selection,
  {
    id: "reader-notes",
    title: "把图表和自己的想法也记下来",
    body: "框选图表或公式保存截图批注，或在「批注与笔记」写下想法。用关键词和颜色筛选批注，点击页码可以回到原文。",
    requiresTab: "paper",
    targetId: "reader-annotations",
    placement: "left"
  },
  paperAgent,
  report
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
