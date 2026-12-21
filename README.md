<div align="center">
  <img src="src-tauri/icons/128x128@2x.png" width="96" alt="AiReadLab 图标" />
  <h1>艾瑞德 · AiReadLab</h1>
  <p><strong>从找到论文，到读懂论文，再到留下自己的研究成果。</strong></p>
  <p>本地优先的论文发现、文献管理、PDF 精读与 AI 研究桌面工作台。</p>
  <p><strong>简体中文</strong> · <a href="README_EN.md">English</a></p>
  <p>
    <a href="https://github.com/HanWu0430/AiReadLab/releases/latest"><img src="https://img.shields.io/github/v/release/HanWu0430/AiReadLab?color=2563eb" alt="最新版本" /></a>
    <a href="https://github.com/HanWu0430/AiReadLab/actions/workflows/ci.yml"><img src="https://github.com/HanWu0430/AiReadLab/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="AGPL-3.0" /></a>
    <img src="https://img.shields.io/badge/macOS-Apple%20Silicon-111827?logo=apple" alt="macOS Apple Silicon" />
    <img src="https://img.shields.io/badge/Windows-x64-0078D4" alt="Windows x64" />
  </p>
  <p><a href="https://github.com/HanWu0430/AiReadLab/releases/latest">下载安装</a> · <a href="#功能演示">功能演示</a> · <a href="#界面预览">界面预览</a> · <a href="#核心功能">核心功能</a> · <a href="#从源码运行">开发指南</a></p>
</div>

## 下载安装

在 [GitHub Releases](https://github.com/HanWu0430/AiReadLab/releases/latest) 下载 **v0.3.2**。安装包已内置 Python 后端，日常使用无需安装 Python、Node.js 或 Rust。

| 系统 | 下载 | 安装方式 |
| --- | --- | --- |
| macOS，Apple Silicon / M 系列 | [AiReadLab-v0.3.2-macOS-AppleSilicon.dmg](https://github.com/HanWu0430/AiReadLab/releases/download/v0.3.2/AiReadLab-v0.3.2-macOS-AppleSilicon.dmg) | 打开 DMG，将「艾瑞德」拖入「应用程序」 |
| Windows，64 位 x64 | [AiReadLab-v0.3.2-Windows-x64-setup.exe](https://github.com/HanWu0430/AiReadLab/releases/download/v0.3.2/AiReadLab-v0.3.2-Windows-x64-setup.exe) | 双击安装程序，按向导操作 |
| 文件校验 | [SHA256SUMS.txt](https://github.com/HanWu0430/AiReadLab/releases/download/v0.3.2/SHA256SUMS.txt) | 核对下载文件的 SHA-256 摘要 |

目前提供上述两种桌面安装包。Intel Mac、Windows ARM 和 Linux 暂无预构建安装包。

> [!IMPORTANT]
> 当前安装包未经商业代码签名，macOS 安装包未经 Apple 公证。请仅从本仓库 Releases 下载，并核对校验值。
>
> **macOS** 如遇开发者验证提示，可在「系统设置 → 隐私与安全性」中查看“仍要打开”。如确认下载来源与文件校验均正确，但仍提示无法打开，可仅针对本应用移除隔离标记。
> ```bash
> xattr -dr com.apple.quarantine "/Applications/艾瑞德.app"
> ```
> **Windows** 如出现 SmartScreen 提示，请先确认文件来源和校验值，再按需选择「更多信息 → 仍要运行」。受组织安全策略管理的电脑请遵循管理员要求。

## 功能演示

点击下方封面体验 [**在线交互式功能演示（Supademo，约 3 分钟）**](https://app.supademo.com/demo/cmxpz0y4m0ch0qmh1rtpapadv)，可按步骤自由点击浏览：

[![AiReadLab 交互式功能演示](docs/screenshots/demo-cover.jpg)](https://app.supademo.com/demo/cmxpz0y4m0ch0qmh1rtpapadv)

演示覆盖完整使用流程：
1. **文献库管理与筛选**：按集合文件夹、阅读进度等多维度组合筛选，查看详情与手动入库。
2. **论文发现与 AI 文献检索**：方向订阅追更、快速临时检索，以及对话式 AI 文献检索（PaperTable）——支持多轮调整条件、切换模型、相关性评分、**`+ Add columns` 结构化信息批量抽取**（如 Datasets 等）及一键存入本地文献库。
3. **PDF 精读与 AI 助手**：打开论文进行划词翻译与批注，在侧边打开 AI 助手切换模型、调用推荐任务与快捷技能（如 `/digest`），并查看基于本地文献库的检索过程与引用证据，**一键跳转到原文对应段落**。

> 该交互式演示基于公开论文（如组合图像检索方向）与真实 AI 输出录制，不含 API Key 或敏感凭据。

## 界面预览

以下截图来自当前版本的真实界面，使用公开学术论文（如 ViT、Composed Image Retrieval 等）与真实 AI 输出演示，不包含 API Key 或敏感凭据。

### 文献库

按集合、标签、阅读状态和附件状态整理文献，在同一页面查看摘要、元数据与批注统计。

![文献库与文献详情](docs/screenshots/library.png)

### PDF 精读与 AI 助手

在论文旁边停靠 AI 助手，执行 `/digest` 等学术指令、查看带页码定位的引用证据，并结合彩色高亮与批注整理笔记。

![PDF 阅读器与 AI 助手](docs/screenshots/reader-agent.png)

### AI 文献检索（PaperTable）

用自然语言检索研究方向，查看相关性评分与理由，并通过 `+ Add columns` 批量抽取数据集、核心方法等结构化对比列。

![PaperTable AI 文献检索与结构化列抽取](docs/screenshots/papertable.png)

### 论文发现

订阅研究方向关键词并增量追更，持续筛选候选池、标记收藏或忽略，一键导入论文与 PDF。

![论文发现与候选池](docs/screenshots/discovery.png)

## 核心功能

| 工作环节 | 功能 |
| --- | --- |
| 发现论文 | 聚合 arXiv、OpenAlex、Semantic Scholar、Crossref，支持研究方向订阅、快速检索、**PaperTable 对话式 AI 文献检索与结构化列抽取**、候选收藏与忽略、去重、下载及导入 |
| 管理文献 | 导入本地 PDF、DOI / arXiv 链接、BibTeX、RIS、CSL JSON，维护集合、标签、阅读进度和文件健康状态 |
| 同步已有文献库 | 只读同步 Zotero SQLite，导入 Mendeley 本地缓存，或配置 Mendeley OAuth 云端同步 |
| 精读 PDF | EmbedPDF / WASM 阅读引擎，多论文标签页、目录、缩略图、书签、全文检索、高亮、划词翻译和引用跳转 |
| 使用 AI | 可停靠的 AI 助手、多会话、流式回复、工具调用、引用溯源，以及写操作确认卡片 |
| 配置模型 | 多 Provider 管理、模型列表与连通性测试、`fast / balanced / reasoning` 路由和回退，兼容 OpenAI 风格 API 与 Ollama |
| 扩展研究能力 | 内置学术 Skill、外部 Skill 导入、脚本源码审核与 SHA-256 信任校验 |
| 沉淀成果 | 预读卡片、Markdown 阅读报告、LaTeX 公式渲染、模板、报告版本历史与导出 |
| 跨论文研究 | 在集合或标签范围内对比论文，可选 Embedding 语义索引、混合检索与 Reranker 精排 |

### 五个常用学术指令

| 指令 | 用途 |
| --- | --- |
| `/digest` | 快速了解研究问题、方法与主要结论 |
| `/deepread` | 深入分析方法、实验与局限 |
| `/notes` | 将批注和阅读要点整理成笔记 |
| `/compare` | 对比多篇论文并整理比较矩阵 |
| `/scout` | 结合本地去重和外部检索寻找相关研究 |

### 第一次使用

1. 安装并打开「艾瑞德」，跟随快速版或完整版新手指引。
2. 在「文献库 → 添加文献」导入 PDF 或已有文献，也可在「发现」检索并导入论文。
3. 如需 AI 能力，在设置中的 AI 服务与模型中心配置自己的服务商、模型和 API Key。使用 Ollama 时需自行安装并启动本地服务。
4. 打开论文，使用批注、翻译和 AI 助手完成阅读，再整理为预读卡片或阅读报告。
5. 需要多文献比较时，在文献库限定集合或标签，再打开 AI 助手使用 `/compare`。

新手指引可在「设置 → 基础设置 → 界面偏好」重新播放。AI、翻译、Embedding 和云端同步依赖相应服务配置，部分服务可能收取费用。PDF 阅读与文献整理可独立使用。

## v0.3.0 更新

- 整合文献库、论文发现与阅读工作区，移除首次启动时的双模式选择，统一研究入口。
- 更新 AI 助手布局、停靠方式、输入控件和空状态，引导使用学术指令。
- 重整设置与新手指引，在打开论文后继续介绍阅读器。
- 更新 PaperTable AI 文献检索与发现界面，并完善 Markdown / 数学公式呈现。
- 完善独立录制环境、后端端口配置和进程管理，保留原有用户数据目录。

完整记录见 [CHANGELOG.md](CHANGELOG.md)。

## 数据与隐私

文献、PDF、批注、报告、会话和索引默认保存在本机。

| 系统 | 默认数据目录 |
| --- | --- |
| macOS / Linux | `~/.paper_read_agent` |
| Windows | `%APPDATA%\PaperReadAgent` |

可通过 `PAPER_AGENT_DATA_DIR` 指定独立目录。升级前建议在退出应用后备份整个数据目录。

- API Key、Embedding Key 和 Mendeley OAuth 凭据也保存在本地 SQLite 中，当前未使用系统钥匙串加密。请保护本机账户和数据目录，避免公开分享数据库。
- 使用云端 AI、翻译、论文发现或第三方同步时，相关请求与必要上下文会发送到对应服务。配置本地模型时，模型服务也需要由你自行管理。
- 本地后端默认仅监听 `127.0.0.1:8765`，没有面向公网的账户与鉴权系统。请勿将其暴露到局域网或互联网。
- 自定义 Skill 脚本以当前用户权限执行。请先审阅来源和代码，再授权运行。
- AI 输出可能有误，请回到论文原文核对结论与引用。

详见 [安全政策](SECURITY.md)。

## 从源码运行

### 环境

- Node.js 22，附带 npm。
- Python 3.11，推荐使用项目独立虚拟环境。发布工作流使用此版本。
- Rust stable 与平台构建依赖，仅桌面开发和打包时需要。参见 [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/)。

```bash
git clone https://github.com/HanWu0430/AiReadLab.git
cd AiReadLab
npm ci
```

**macOS / Linux**

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r backend/requirements.txt
./.venv/bin/python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8765
```

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8765
```

另开终端运行 `npm run dev`，然后访问 <http://127.0.0.1:5173>。后端健康检查为 <http://127.0.0.1:8765/health>。

桌面开发可直接运行 `npm run tauri:dev`。Tauri 会管理本地后端进程，优先使用项目 `.venv` 中的 Python。可用 `PAPER_AGENT_PYTHON` 指定解释器。

### 构建安装包

先构建内置后端，再在目标系统上打包。

```bash
# macOS / Linux
./.venv/bin/python -m pip install pyinstaller
./.venv/bin/python scripts/build_backend.py
npm run tauri:build
```

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe scripts\build_backend.py
npm run tauri:build -- --bundles nsis
```

`scripts/build_backend.py` 会冻结 Python 后端并检查 `/health` 和 `/settings`。桌面产物位于 `src-tauri/target/release/bundle/`。标签 `v*` 会触发 [发布工作流](.github/workflows/release.yml)，分别在 macOS 与 Windows runner 上构建、生成 SHA-256 校验值并上传至 Releases。

### 验证

```bash
npm run verify
# macOS / Linux
./.venv/bin/python -m pytest backend/tests -q
# Windows PowerShell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
# 需要 Rust
cargo check --manifest-path src-tauri/Cargo.toml
```

如需演示样本，可在指定的独立数据目录中运行 `python -m backend.app.demo_data --reset`。该命令生成虚构测试文献，仅重建 `demo-fixture` 来源的数据。macOS 还可双击「启动录制环境.command」使用独立录制工作区，「新建空白录制环境.command」会创建新的空白录制配置。

## 技术结构

```text
src/                     React + TypeScript 界面、PDF 阅读器与 AI 助手
backend/app/             FastAPI、SQLite、PDF 解析、发现、同步与 Agent
backend/tests/           后端 API 与工作流测试
src-tauri/               Tauri 2 / Rust 桌面壳和打包配置
scripts/                 后端冻结、独立演示环境
.github/workflows/       跨平台 CI 与安装包发布
docs/                    界面截图、版本说明和验收文档
```

前端通过本机 HTTP / SSE 调用 FastAPI，后端使用 PyMuPDF 解析论文，并按配置访问学术数据源或模型服务。Tauri 负责桌面窗口及后端生命周期。

## 贡献与许可

欢迎通过 [Issues](https://github.com/HanWu0430/AiReadLab/issues) 反馈问题与建议，或提交 Pull Request。开发约定见 [CONTRIBUTING.md](CONTRIBUTING.md)，行为规范见 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

其他资料包括 [英文说明](README_EN.md)、[UI 验收清单](docs/UI-smoke-checklist.md)、[功能记录](docs/平台功能记录.md) 和 [Mendeley 集成说明](docs/Mendeley联动调研.md)。验收与调研文档包含历史记录，当前功能入口请以本 README 和应用界面为准。

项目按 [GNU AGPL-3.0](LICENSE) 发布，包含遵循该许可的 PyMuPDF。使用、修改与分发时请遵守许可要求。

Copyright © 2026 HanWu0430
