<div align="center">
  <img src="src-tauri/icons/128x128@2x.png" width="112" alt="艾瑞德 AiReadLab Logo" />

  <h1>艾瑞德 · AiReadLab</h1>

  <p><strong>把论文发现、文献管理、PDF 精读与 AI 研究工作流，收进一个本地优先的桌面工作台。</strong></p>

  <p>
    面向研究生、科研人员与重度论文读者，从发现一篇论文，到留下可检索、可追溯的研究成果。
  </p>

  <p>
    <strong>简体中文</strong> · <a href="README_EN.md">English</a>
  </p>

  <p>
    <img src="https://img.shields.io/badge/status-active%20development-F59E0B" alt="Development status" />
    <img src="https://img.shields.io/badge/version-0.2.0-2563EB" alt="Version 0.2.0" />
    <a href="https://github.com/HanWu0430/AiReadLab/actions/workflows/ci.yml">
      <img src="https://github.com/HanWu0430/AiReadLab/actions/workflows/ci.yml/badge.svg" alt="CI" />
    </a>
    <img src="https://img.shields.io/badge/React-18-149ECA?logo=react&logoColor=white" alt="React 18" />
    <img src="https://img.shields.io/badge/Tauri-2-24C8DB?logo=tauri&logoColor=white" alt="Tauri 2" />
    <img src="https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
    <a href="LICENSE">
      <img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="AGPL-3.0 License" />
    </a>
  </p>

  <p>
    <a href="#-为什么做这个项目">项目理念</a> ·
    <a href="#-两种工作模式">工作模式</a> ·
    <a href="#-功能地图">功能地图</a> ·
    <a href="#-快速开始">快速开始</a> ·
    <a href="#-参与贡献">参与贡献</a>
  </p>
</div>

> [!IMPORTANT]
> 本项目已发布 **v0.2.0 桌面安装包（macOS Apple Silicon & Windows x64）**，内置冻结后的 Python 后端 sidecar，无需配置 Python/Node 环境即可开箱即用！前往 [GitHub Releases](https://github.com/HanWu0430/AiReadLab/releases/latest) 直接下载，或按下方说明从源码运行。

## 💡 为什么做这个项目

一篇论文从“被发现”到“真正转化为自己的知识”，通常要在检索网站、文献管理器、PDF 阅读器、翻译工具、AI 对话窗口和笔记软件之间反复切换。上下文在切换中不断丢失，批注与结论也很难重新溯源。

**艾瑞德（AiReadLab）** 将这条链路整合进一个本地优先的桌面工作台：

1. 从多个学术数据源发现论文，或导入已有 Zotero / Mendeley / 本地文献库。
2. 在同一工作台统一管理文件健康状态、元数据、标签、集合与阅读进度。
3. 在内置高性能 PDF 阅读器中完成检索、荧光批注、划词流式翻译、引用跳转与结构化解析。
4. 随时唤起 AI 研究 Agent 抽屉，结合多模型路由与自定义 Skill 进行精读、笔记整理与报告沉淀。
5. 需要跨文献研究时，再按需开启知识库能力，构建可追溯的语义检索与研究主题工作台。

它不是一个强迫你配置复杂 RAG 才能使用的工具。只想管理和精读单篇论文的用户，可以停留在轻量的**基础阅读模式**；需要跨文献召回与主题研究时，再一键开启**知识库研究模式**。

## ✨ 核心亮点

| 亮点 | 能解决什么问题 |
| --- | --- |
| 🧭 双工作模式 | 在“基础阅读”与“知识库研究”之间即时切换，不删除论文、批注或已有索引 |
| 🔎 发现到阅读闭环 | 聚合 arXiv、OpenAlex、Semantic Scholar、Crossref 候选，支持筛选、去重、下载与解析 |
| 📚 多来源文献管理 | 支持本地 PDF、DOI/arXiv、BibTeX/RIS/CSL JSON、Zotero 只读同步与 Mendeley 同步 |
| 📖 高性能 PDF 精读 | 基于 `@embedpdf/engine` (WASM)，支持多标签页、目录/缩略图/书签、划词高亮、流式翻译与引用跳转 |
| 🤖 AI Agent 与多模型中心 | 悬浮 AI 助手抽屉 + 多 Provider 模型中心（按 `fast / balanced / reasoning` 档位自动路由与回退） |
| 🧩 可扩展 Skill 体系 | 内置 `/digest`、`/deepread`、`/notes`、`/compare`、`/scout` 五大学术指令，支持导入外部 Skill 与 SHA-256 源码信任审核 |
| 🧠 可选知识库 | 精确页码切块、RRF 混合检索、独立 Embedding 与 Reranker 配置、跨语言单篇深搜、全库问答与研究主题工作台 |
| 🏠 本地优先 | SQLite、PDF、批注、报告与索引全部默认保存在本机，外部 AI 与同步完全由用户自主配置 |

## 🧭 两种工作模式

项目使用一套代码、一套本地数据与两种渐进式界面能力，而不是割裂的版本：

| 能力 | 基础阅读 | 知识库研究 |
| --- | :---: | :---: |
| 论文发现与候选池 | ✅ | ✅ |
| PDF、DOI、arXiv、BibTeX/RIS/CSL JSON 导入 | ✅ | ✅ |
| Zotero / Mendeley 只读同步 | ✅ | ✅ |
| EmbedPDF 精读、搜索、目录、书签与荧光批注 | ✅ | ✅ |
| 划词流式翻译、AI Agent 抽屉、多模型中心与 Skill | ✅ | ✅ |
| 预读卡片、阅读报告与版本历史 | ✅ | ✅ |
| 跨文献知识深搜 |  | ✅ |
| 知识块与 Embedding 向量索引 |  | ✅ |
| 语义/混合检索与全库问答 |  | ✅ |
| 研究主题工作台 |  | ✅ |

> 切换模式不会删除任何数据。切回基础阅读后会保留已有知识块与向量；重新启用知识库研究后可继续使用或按需更新索引。

## 🔄 典型工作流

```mermaid
flowchart LR
    A["发现论文或导入文献"] --> B["整理文献库"]
    B --> C["EmbedPDF 精读"]
    C --> D["批注 · 流式翻译 · AI Agent / Skill"]
    D --> E["预读卡片与阅读报告"]
    E --> F{"是否需要跨文献研究"}
    F -->|否| G["继续阅读与整理"]
    F -->|是| H["知识块 · 语义检索 · 全库问答"]
    H --> I["研究主题与证据沉淀"]
```

## 🧩 功能地图

### 🔭 论文发现

- 同时接入 **arXiv、OpenAlex、Semantic Scholar 与 Crossref**。
- 保存研究方向配置，按关键词与条件刷新最新候选。
- 查看摘要、作者、来源、年份、arXiv comment 与 PDF 可用状态。
- 支持收藏、忽略、批量导入、PDF 下载与本地重复文献识别。
- 支持将候选池导出为 Markdown 或 CSV。

### 📚 文献导入与管理

- 导入本地 PDF，或通过 DOI / arXiv 链接自动补全文献元数据。
- 支持 **BibTeX、RIS 与 CSL JSON** 元数据导入与整库导出，以及单篇完整 Markdown 归档导出。
- 只读同步 Zotero SQLite 数据库，不写回原始库。
- 支持探测导入 Mendeley Reference Manager 本地缓存，以及通过 Mendeley OAuth 同步云端文献、文件引用、文件夹与批注。
- 追踪文件健康状态（可阅读、云端未下载、无 PDF、文件丢失），支持批量管理阅读状态、标签与集合，以及从 PDF 内容智能推断标题与补全元数据。

### 📖 PDF 精读（EmbedPDF）

- 基于 **`@embedpdf/engine` + `@embedpdf/react`** WebAssembly 引擎构建，支持多论文标签页并持久化阅读上下文。
- 支持连续滚动 / 单页模式、滚轮缩放、旋转、页码跳转与右侧助手折叠/专注模式。
- 提供页面缩略图、PDF 内置目录、手动书签、全文搜索与批注导航。
- 支持荧光色板选区高亮、划词快捷操作栏、流式翻译、引用跳转，以及自动正文与章节提取。

### 🤖 AI 助手、多模型中心与自定义 Skill

- **悬浮 AI Agent 抽屉**：在阅读或文献库界面随时唤起，支持多会话管理、流式思考与工具调用、基于论文页码/章节/批注的溯源回答，以及需要用户确认的写操作提案卡片（如自动保存批注、更新元数据）。
- **多 Provider 模型中心（Provider Hub）**：内置 OpenAI、DeepSeek、通义千问（DashScope）、智谱 GLM、Moonshot / Kimi、硅基流动（SiliconFlow）、第三方聚合网关与本地 Ollama 预设；支持多模型拉取、批量连通性测试、配置导入导出，以及按 `fast / balanced / reasoning` 档位自动路由与故障回退。
- **自定义 Skill 体系**：
  - 内置快捷学术指令：`/digest`（论文快速速览）、`/deepread`（精读方法与实验拆解）、`/notes`（批注整理与要点提炼）、`/compare`（跨论文对比矩阵与综述）、`/scout`（本地去重与外部学术调研）。
  - AI 回答、预读卡片与阅读报告支持 **KaTeX LaTeX 数学公式渲染**。
  - 支持导入外部 Skill 包（含可选的 `python` / `sh` / `node` / `executable` 本地脚本工具），在执行前提供源码审查、免责声明确认与 **SHA-256 代码指纹** 防篡改校验。

### 📝 预读卡片与阅读报告

- 生成结构化的预读卡片与完整阅读报告草稿，支持 Markdown 编辑与实时渲染预览。
- 保留完整报告版本历史，支持随时恢复旧版本与标记最终稿。
- 支持自定义模板，并在调用模型前校验提示词变量与证据占位符。

### 🧠 知识库研究（可选）

- 将元数据、PDF 正文、章节、批注与报告切分为可追溯知识块。
- 独立配置 Embedding 服务、模型与批量参数（支持本地 Hash 测试与远端/Ollama 向量服务），仅由用户显式触发索引生成，避免静默费用。
- 支持关键词、语义与混合检索，全库问答展示检索与生成进度并返回引用证据。
- 支持创建研究主题，围绕具体研究问题组织文献、执行限定范围检索、问答与摘要。

## 🏗️ 技术架构

```mermaid
flowchart LR
    subgraph Client["本地客户端"]
        Tauri["Tauri 2 桌面壳 (Rust)"]
        UI["React 18 + TypeScript + Vite + EmbedPDF"]
        API["FastAPI 本地后端 (Python)"]
        DB[("SQLite")]
        Files["PDF 与本地应用数据"]

        Tauri --> UI
        UI -->|"HTTP 127.0.0.1"| API
        API --> DB
        API --> Files
    end

    API --> PDF["PyMuPDF 正文与章节解析"]
    API --> Agent["AI Agent / Provider Hub / Skills"]
    Agent --> AI["OpenAI-compatible / Ollama"]
    API --> Discovery["arXiv / OpenAlex / Semantic Scholar / Crossref"]
    API --> Managers["Zotero / Mendeley"]
```

| 层级 | 技术 | 主要职责 |
| --- | --- | --- |
| 前端 | React 18、TypeScript、Vite、`@embedpdf/engine`、`@embedpdf/react`、Lucide | 工作台、PDF 阅读器、Agent 抽屉、模型中心、Skill 管理与设置 |
| 桌面端 | Tauri 2、Rust | 桌面窗口、本地后端 sidecar 生命周期与进程组清理 |
| 后端 | FastAPI、httpx、PyMuPDF、PyYAML | 本地 REST/SSE API、PDF 解析、文献同步、AI Agent 与检索编排 |
| 数据 | SQLite、本地文件系统 | 文献、批注、报告、Agent 会话、知识块、向量与 PDF |
| 测试 | Vitest、Testing Library、pytest | 前端组件、工作流冒烟、后端 API 与跨平台验证 |

## 🚀 快速开始

### 方式一：直接下载桌面安装包（推荐普通用户）

前往 **[GitHub Releases 最新版本](https://github.com/HanWu0430/AiReadLab/releases/latest)** 下载对应系统的安装包（已内置后端，无需安装 Python / Node.js）：

| 平台 | 文件名 | 说明 |
| --- | --- | --- |
| **macOS (Apple Silicon / M 系列)** | `AiReadLab-v*-macOS-AppleSilicon.dmg` | 打开 DMG，将「艾瑞德」拖入「应用程序」 |
| **Windows (x64)** | `AiReadLab-v*-Windows-x64-setup.exe` | 双击运行向导完成安装（支持简体中文 / 英文） |

> [!TIP]
> **首次打开提示说明（未购买商业代码签名证书）**：
> - **macOS**：若系统提示“无法验证开发者”或“已损坏，无法打开”，在终端执行一次：
>   ```bash
>   xattr -cr /Applications/艾瑞德.app
>   ```
>   或在「系统设置 → 隐私与安全性」中点击“仍要打开”。
> - **Windows**：若 SmartScreen 弹出蓝色保护提示，点击 **「更多信息」→「仍要运行」** 即可。

### 方式二：从源码运行（适合开发者与贡献者）

#### 1. 环境要求

| 环境 | 要求 |
| --- | --- |
| Node.js | 18 或更高版本（推荐 20 LTS），附带 npm |
| Python | 3.9 或更高版本，推荐 3.11 |
| Rust | 仅运行或构建 Tauri 桌面端时需要 |
| 操作系统 | 支持 macOS、Windows 与 Linux 源码运行（桌面端主要在 macOS / Windows 验证） |

> 推荐在项目目录创建独立 `.venv`。如使用 Conda，请为本项目建立独立环境，不要安装到 `base` 环境。

### 2. 克隆仓库并安装依赖

```bash
git clone https://github.com/HanWu0430/AiReadLab.git
cd AiReadLab
```

**macOS / Linux**

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r backend/requirements.txt
npm ci
```

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm ci
```

### 3. 启动本地后端

**macOS / Linux**

```bash
./.venv/bin/python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8765
```

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8765
```

后端启动后可访问：

- 健康检查：http://127.0.0.1:8765/health
- OpenAPI 文档：http://127.0.0.1:8765/docs

### 4. 启动前端

新开一个终端，在项目根目录运行：

```bash
npm run dev
```

浏览器打开 http://127.0.0.1:5173。首次进入会引导选择工作模式与新手指引方式。

### 5. 可选：运行 Tauri 桌面开发模式

安装 [Rust](https://www.rust-lang.org/tools/install) 后执行：

```bash
npm run tauri:dev
```

Tauri 会优先查找项目 `.venv` 中的 Python 并管理后端进程，也可通过环境变量 `PAPER_AGENT_PYTHON` 指定解释器路径。

### 6. 可选：构建桌面安装包（含后端 sidecar）

先使用项目 `.venv` 构建冻结后的 Python 后端 sidecar：

**macOS / Linux**

```bash
./.venv/bin/python -m pip install pyinstaller
./.venv/bin/python scripts/build_backend.py
```

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe scripts\build_backend.py
```

构建脚本会生成平台对应的 `paper-agent-backend` / `paper-agent-backend.exe` 到 `src-tauri/paper-agent-backend/` 并执行 `/health` 冒烟验证。完成后执行：

```bash
npm run tauri:build
```

> macOS（Apple Silicon）已完成 sidecar 嵌入与 `.app` 启停清理验收；Windows 安装包与正式代码签名流程仍在完善中。

## 🧪 演示数据与测试

### 写入本地演示数据

如果没有本地 Zotero / Mendeley 数据，可一键写入独立验收示例（包含示例论文、PDF、批注、报告、知识块、研究主题与发现候选）：

```bash
# macOS / Linux
./.venv/bin/python -m backend.app.demo_data --reset

# Windows PowerShell
.\.venv\Scripts\python.exe -m backend.app.demo_data --reset
```

`--reset` 仅重建 `demo` 来源的样本，不会影响其他来源文献。

### 运行自动化验证

```bash
npm run verify
npm run smoke:web
./.venv/bin/python -m pytest backend/tests -q
```

## 🔐 数据、隐私与安全

默认本地数据目录（可通过 `PAPER_AGENT_DATA_DIR` 自定义）：

- **macOS / Linux**：`~/.paper_read_agent`
- **Windows**：`%APPDATA%\PaperReadAgent`

> [!WARNING]
> 本项目为本地单用户桌面工作台，后端仅监听 `127.0.0.1:8765`。API Key、Embedding Key 与 Mendeley OAuth 凭据与其他应用数据一样仅保存在本地 SQLite 数据库中，不会上传到任何项目方服务器；使用云端模型或第三方同步时，必要上下文会发往你自行配置的服务商。关于安全边界、自定义 Skill 脚本审核机制及漏洞上报方式，请阅读 [SECURITY.md](SECURITY.md)。

## 📚 项目文档

| 文档 | 用途 |
| --- | --- |
| [English README](README_EN.md) | 英文版项目说明 |
| [平台功能记录与验收清单](docs/平台功能记录.md) | 已实现功能列表与验收要点 |
| [UI Smoke Checklist](docs/UI-smoke-checklist.md) | 核心界面与工作流手动冒烟清单 |
| [Mendeley 联动调研](docs/Mendeley联动调研.md) | 本地缓存、OAuth 与官方 API 集成方案说明 |
| [贡献指南](CONTRIBUTING.md) | 开发环境、测试命令与 PR 规范 |
| [安全政策](SECURITY.md) | 本地安全模型、凭据说明与漏洞反馈方式 |
| [变更日志](CHANGELOG.md) | 版本变更记录 |

## 🗺️ Roadmap

- [ ] 完善 Windows 桌面端 sidecar 验收、跨平台安装包自动发布（GitHub Releases）与代码签名。
- [ ] 补充真实界面截图、演示动图与完整用户使用手册。
- [ ] 增强 PDF 版面、图表、公式与参考文献的结构化解析能力。
- [ ] 持续扩展学术内置 Skill 与多文献对比研究工作流。
- [ ] 持续完善 Zotero / Mendeley 真实大规模文献库兼容与同步诊断。

## 🤝 参与贡献

欢迎提交 Issue、功能建议与 Pull Request！开始前请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 📄 License

本项目基于 [GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE) 开源。

```text
Copyright (C) 2026 HanWu0430
```

> 本项目后端使用 [PyMuPDF](https://pymupdf.readthedocs.io/)（AGPL-3.0）进行 PDF 正文与章节解析，因此整套项目遵循 AGPL-3.0 协议发布。在遵守 AGPL-3.0 条款的前提下，你可以自由使用、修改与分发本项目。

---

<div align="center">
  <p>如果 AiReadLab 对你的科研与论文阅读工作流有帮助，欢迎点一个 Star，或通过 Issue 分享你的研究痛点！</p>
</div>
