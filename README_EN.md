<div align="center">
  <img src="src-tauri/icons/128x128@2x.png" width="112" alt="AiReadLab Logo" />

  <h1>AiReadLab · 艾瑞德</h1>

  <p><strong>A local-first desktop workbench uniting paper discovery, library management, deep PDF reading, and AI research workflows.</strong></p>

  <p>
    Built for graduate students, researchers, and heavy paper readers — from discovering a paper to preserving searchable, traceable research insights.
  </p>

  <p>
    <a href="README.md">简体中文</a> · <strong>English</strong>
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
    <a href="#-why-aireadlab">Why AiReadLab</a> ·
    <a href="#-dual-workspace-modes">Workspace Modes</a> ·
    <a href="#-feature-overview">Features</a> ·
    <a href="#-quick-start">Quick Start</a> ·
    <a href="#-contributing">Contributing</a>
  </p>
</div>

> [!IMPORTANT]
> **AiReadLab v0.2.0 desktop installers (macOS Apple Silicon & Windows x64) are now available** on [GitHub Releases](https://github.com/HanWu0430/AiReadLab/releases/latest) with the Python backend bundled as a self-contained sidecar — no Python or Node.js setup required. Note: the desktop UI is currently in Simplified Chinese; code signing/notarization is not yet enabled (see first-launch notes below).

## 💡 Why AiReadLab

Turning a paper into durable research knowledge usually means bouncing across search portals, reference managers, PDF viewers, translation tools, AI chat windows, and note-taking apps — losing context and traceability at every jump.

**AiReadLab** connects the entire loop inside a single local-first desktop workbench:

1. Discover papers across multiple scholarly APIs or sync existing libraries from Zotero / Mendeley / local files.
2. Manage PDF health, metadata, tags, collections, and reading progress in one workspace.
3. Deep-read papers with an integrated WebAssembly PDF viewer supporting highlights, streaming translation, citation jumping, and structured text/section extraction.
4. Summon the floating AI Research Agent with multi-provider routing and extensible Skills for guided reading, note organization, and report drafting.
5. Opt into the Knowledge Base mode whenever you need cross-paper semantic search, library-wide Q&A, and topic workspaces.

## ✨ Highlights

| Highlight | What It Solves |
| --- | --- |
| 🧭 Dual Workspace Modes | Switch seamlessly between *Basic Reading* and *Knowledge Base Research* without deleting papers, notes, or indexes |
| 🔎 Discovery-to-Reading Loop | Search arXiv, OpenAlex, Semantic Scholar, and Crossref with deduplication, curation, PDF download, and parsing |
| 📚 Multi-Source Library | Local PDFs, DOI/arXiv, BibTeX/RIS/CSL JSON, read-only Zotero SQLite sync, and Mendeley cache/OAuth sync |
| 📖 Deep PDF Reading | Powered by `@embedpdf/engine` (WASM): multi-tab reader, outlines, thumbnails, bookmarks, search, highlights, streaming translation & citation jumps |
| 🤖 AI Agent & Provider Hub | Floating Agent drawer with tool calling and multi-provider routing (`fast / balanced / reasoning` tiers + automatic fallback) |
| 🧩 Extensible Skill System | Built-in academic slash skills (`/digest`, `/deepread`, `/notes`, `/compare`, `/scout`) plus importable custom Skills with SHA-256 code-fingerprint trust review |
| 🧠 Optional Knowledge Base | Page-exact chunking, RRF hybrid retrieval, independent Embedding & Reranker settings, cross-lingual search, library Q&A, and Research Topics |
| 🏠 Local-First | SQLite database, PDFs, annotations, reports, and indexes live on your machine by default |

## 🧭 Dual Workspace Modes

| Capability | Basic Reading | Knowledge Base Research |
| --- | :---: | :---: |
| Paper discovery & candidate pool | ✅ | ✅ |
| PDF, DOI, arXiv, BibTeX/RIS/CSL JSON import | ✅ | ✅ |
| Zotero / Mendeley read-only sync | ✅ | ✅ |
| EmbedPDF reading, search, outline, bookmarks & highlights | ✅ | ✅ |
| Streaming translation, AI Agent drawer, Provider Hub & Skills | ✅ | ✅ |
| Pre-read cards, reading reports & version history | ✅ | ✅ |
| Cross-paper knowledge search |  | ✅ |
| Knowledge chunks & Embedding vector index |  | ✅ |
| Semantic/hybrid retrieval & library-wide Q&A |  | ✅ |
| Research Topic workspace |  | ✅ |

## 🧩 Feature Overview

- **Paper Discovery**: Query **arXiv, OpenAlex, Semantic Scholar, and Crossref**, save research tracks, curate candidate pools (star/ignore/batch import), detect duplicates against your local library, and export to Markdown/CSV.
- **Library Management**: Import local PDFs or metadata (`BibTeX`, `RIS`, `CSL JSON`, DOI/arXiv links), sync Zotero (read-only SQLite) and Mendeley (local cache or official OAuth API), track file health, enrich metadata, infer titles from PDFs, and export libraries or full single-paper Markdown archives.
- **Deep PDF Reader (`@embedpdf/engine`)**: Multi-tab reading, continuous & single-page layouts, wheel zoom, rotation, outline/thumbnails/bookmarks/search, fluorescent highlight palette, quick selection action bar, streaming translation, and citation jumping.
- **AI Agent, Provider Hub & Custom Skills**:
  - Floating Agent drawer with persistent sessions, streaming responses, page-cited evidence retrieval, and confirmation cards for write actions.
  - **Provider Hub** with presets for OpenAI, DeepSeek, Qwen (DashScope), Zhipu GLM, Moonshot/Kimi, SiliconFlow, custom OpenAI-compatible gateways, and local Ollama, supporting tier-based routing (`fast`, `balanced`, `reasoning`) and fallback.
  - Built-in skills (`/digest`, `/deepread`, `/notes`) and importable custom Skills with optional local script tools (`python`, `sh`, `node`, `executable`) protected by explicit source review and pre-execution SHA-256 verification.
- **Pre-read Cards & Reading Reports**: Customizable Markdown templates, pre-flight variable/evidence validation, version history, restore, and final draft locking.
- **Optional Knowledge Base**: Traceable chunking, independent Embedding configuration (triggered explicitly by the user), hybrid search, library-wide Q&A progress indicator, and scoped Research Topics.

## 🏗️ Architecture

| Layer | Stack | Responsibility |
| --- | --- | --- |
| Frontend | React 18, TypeScript, Vite, `@embedpdf/engine`, `@embedpdf/react`, Lucide | Workspace UI, PDF reader, Agent drawer, Provider Hub, Skill manager |
| Desktop | Tauri 2, Rust | Native window shell & managed Python sidecar lifecycle |
| Backend | FastAPI, httpx, PyMuPDF, PyYAML | Local REST/SSE API, PDF parsing, sync, AI Agent & retrieval orchestration |
| Storage | SQLite, local filesystem | Library metadata, annotations, reports, sessions, chunks, vectors & PDFs |
| Testing | Vitest, Testing Library, pytest | Frontend smoke/component tests & backend API integration tests |

## 🚀 Quick Start

### Option 1: Download Desktop Installers (Recommended)

Download the standalone installer for your OS from **[GitHub Releases](https://github.com/HanWu0430/AiReadLab/releases/latest)** (the Python backend is bundled inside — no Python or Node.js required):

| Platform | Asset | Notes |
| --- | --- | --- |
| **macOS (Apple Silicon)** | `AiReadLab-v*-macOS-AppleSilicon.dmg` | Open the DMG and drag **艾瑞德** into Applications |
| **Windows (x64)** | `AiReadLab-v*-Windows-x64-setup.exe` | Run the setup wizard (Simplified Chinese / English) |

> [!TIP]
> **First-launch notes (unsigned open-source build)**:
> - **macOS**: If Gatekeeper warns the app is damaged or from an unidentified developer, run once in Terminal:
>   ```bash
>   xattr -cr /Applications/艾瑞德.app
>   ```
> - **Windows**: If SmartScreen prompts, click **More info → Run anyway**.

### Option 2: Run from Source

#### Prerequisites

- **Node.js** 18+ (20 LTS recommended) with npm
- **Python** 3.9+ (3.11 recommended)
- **Rust** (only required for Tauri desktop development/builds)

### 1. Clone & Install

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

### 2. Start the Local Backend

```bash
# macOS / Linux
./.venv/bin/python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8765

# Windows PowerShell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8765
```

Health check: http://127.0.0.1:8765/health · API docs: http://127.0.0.1:8765/docs

### 3. Start the Frontend

```bash
npm run dev
```

Open http://127.0.0.1:5173 in your browser.

### 4. Optional: Desktop Dev Mode & Packaging

```bash
# Desktop development mode (requires Rust)
npm run tauri:dev

# Build PyInstaller backend sidecar + Tauri desktop bundle
./.venv/bin/python -m pip install pyinstaller
./.venv/bin/python scripts/build_backend.py
npm run tauri:build
```

### 5. Seed Demo Data & Run Tests

```bash
# Populate local demo papers, PDFs, annotations, reports, and topics
./.venv/bin/python -m backend.app.demo_data --reset

# Run frontend and backend verification suites
npm run verify
npm run smoke:web
./.venv/bin/python -m pytest backend/tests -q
```

## 🔐 Privacy & Security

Default local data directory (customizable via `PAPER_AGENT_DATA_DIR`):

- **macOS / Linux**: `~/.paper_read_agent`
- **Windows**: `%APPDATA%\PaperReadAgent`

API keys and Mendeley OAuth credentials are stored solely in the local SQLite database and never sent to any AiReadLab server. Context is sent to external AI/academic APIs only when you configure and trigger them. See [SECURITY.md](SECURITY.md) for the full local threat model, Skill script trust model, and vulnerability reporting instructions.

## 🤝 Contributing

Issues, feature requests, and Pull Requests are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) before getting started.

## 📄 License

This project is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [LICENSE](LICENSE) for the full text.

```text
Copyright (C) 2026 HanWu0430
```

> AiReadLab uses [PyMuPDF](https://pymupdf.readthedocs.io/) (AGPL-3.0) for server-side PDF text and section extraction; accordingly, this project is distributed under AGPL-3.0.
