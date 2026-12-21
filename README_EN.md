<div align="center">
  <img src="src-tauri/icons/128x128@2x.png" width="96" alt="AiReadLab icon" />
  <h1>AiReadLab · 艾瑞德</h1>
  <p><strong>Discover papers, read deeply, and build your research output.</strong></p>
  <p>A local-first desktop workspace for paper discovery, library management, PDF reading, and AI-assisted research.</p>
  <p><a href="README.md">简体中文</a> · <strong>English</strong></p>
  <p>
    <a href="https://github.com/HanWu0430/AiReadLab/releases/latest"><img src="https://img.shields.io/github/v/release/HanWu0430/AiReadLab?color=2563eb" alt="Latest release" /></a>
    <a href="https://github.com/HanWu0430/AiReadLab/actions/workflows/ci.yml"><img src="https://github.com/HanWu0430/AiReadLab/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="AGPL-3.0" /></a>
  </p>
  <p><a href="https://github.com/HanWu0430/AiReadLab/releases/latest">Download</a> · <a href="#interactive-demo">Demo</a> · <a href="#screenshots">Screenshots</a> · <a href="#features">Features</a> · <a href="#development">Development</a></p>
</div>

## Download

Get **v0.3.2** from [GitHub Releases](https://github.com/HanWu0430/AiReadLab/releases/latest). Installers include the Python backend. Python, Node.js, and Rust are unnecessary for normal use.

| Platform | Asset | Installation |
| --- | --- | --- |
| macOS, Apple Silicon / M-series | [AiReadLab-v0.3.2-macOS-AppleSilicon.dmg](https://github.com/HanWu0430/AiReadLab/releases/download/v0.3.2/AiReadLab-v0.3.2-macOS-AppleSilicon.dmg) | Open the DMG and drag 艾瑞德 into Applications |
| Windows, x64 | [AiReadLab-v0.3.2-Windows-x64-setup.exe](https://github.com/HanWu0430/AiReadLab/releases/download/v0.3.2/AiReadLab-v0.3.2-Windows-x64-setup.exe) | Run the installer |
| Integrity checks | [SHA256SUMS.txt](https://github.com/HanWu0430/AiReadLab/releases/download/v0.3.2/SHA256SUMS.txt) | Compare the downloaded file's SHA-256 hash |

Prebuilt packages currently cover these two platforms. Intel Mac, Windows ARM, and Linux packages are unavailable.

> [!IMPORTANT]
> Installers lack commercial code signatures. The macOS package is also unnotarized. Download from this repository's Releases and verify checksums.
>
> On **macOS**, check System Settings → Privacy & Security for Open Anyway. If opening is still blocked after confirming the source and checksum, remove the quarantine attribute for this app only.
> ```bash
> xattr -dr com.apple.quarantine "/Applications/艾瑞德.app"
> ```
> On **Windows**, verify the source and checksum before choosing More info → Run anyway in SmartScreen, if appropriate. Follow your administrator's policies on managed computers.

## Interactive Demo

Click the banner below to walk through the [**interactive Supademo walkthrough (~3 min, Chinese UI)**](https://app.supademo.com/demo/cmxpz0y4m0ch0qmh1rtpapadv) at your own pace:

[![AiReadLab interactive demo](docs/screenshots/demo-cover.jpg)](https://app.supademo.com/demo/cmxpz0y4m0ch0qmh1rtpapadv)

What it covers:
1. **Library organization & filtering**: Combine collection folders, reading status, and metadata filters, inspect details, and add papers.
2. **Paper discovery & AI search**: Saved topic feeds, quick keyword search, and conversational AI search (PaperTable) with multi-turn refinement, model switching, relevance scoring, **`+ Add columns` structured extraction** (e.g., datasets), and one-click save to library.
3. **PDF reading & AI assistant**: Selection translation, annotations, dockable AI assistant with model switching, quick skills (e.g., `/digest`), visible library-retrieval steps, and **one-click jump from citations back to the source passage**.

> Recorded using public papers and live AI outputs; contains no API keys or private credentials.

## Screenshots

Captured from the current application using public academic papers (e.g., ViT and Composed Image Retrieval) and live AI outputs; contains no API keys or sensitive credentials.

### Library

![Library and paper details](docs/screenshots/library.png)

### PDF reader and AI assistant

![PDF reader and AI assistant](docs/screenshots/reader-agent.png)

### AI literature search (PaperTable)

![PaperTable AI literature search and structured columns](docs/screenshots/papertable.png)

### Discovery

![Paper discovery and candidate pool](docs/screenshots/discovery.png)

## Features

| Workflow | Capabilities |
| --- | --- |
| Discover | arXiv, OpenAlex, Semantic Scholar, Crossref, saved topics, quick search, **PaperTable conversational AI search & structured column extraction**, candidate curation, deduplication, PDF download and import |
| Organize | Local PDF, DOI / arXiv, BibTeX, RIS, CSL JSON, collections, tags, reading status and file health |
| Sync | Read-only Zotero SQLite sync, Mendeley cache import, optional Mendeley OAuth cloud sync |
| Read | EmbedPDF / WASM, multiple paper tabs, outline, thumbnails, bookmarks, search, highlights, selection translation and citation navigation |
| Research with AI | Dockable assistant, sessions, streamed replies, tool calls, evidence references and confirmation cards for write actions |
| Choose models | Multiple providers, connectivity tests, `fast / balanced / reasoning` routing and fallbacks, OpenAI-compatible APIs and Ollama |
| Extend | Academic Skills, external Skill import, script source review and SHA-256 trust verification |
| Write | Pre-read cards, Markdown reports, LaTeX rendering, templates, report history and export |
| Compare papers | Collection/tag-scoped research, optional embeddings, hybrid retrieval and reranking |

| Command | Purpose |
| --- | --- |
| `/digest` | Summarize the research question, approach and findings |
| `/deepread` | Examine methods, experiments and limitations |
| `/notes` | Organize annotations and reading notes |
| `/compare` | Compare multiple papers in a structured matrix |
| `/scout` | Find related work with local deduplication and external search |

## First use

1. Open the app and follow the quick or full onboarding guide.
2. Import papers through 文献库 → 添加文献, or search through 发现.
3. Configure your provider, model and API key in settings to use AI. Ollama requires a separately installed, running local service.
4. Open a paper, annotate it, ask the assistant questions, and organize findings in a report.
5. Filter the library by collection or tag and use `/compare` for multi-paper research.

Replay onboarding from 设置 → 基础设置 → 界面偏好. AI, translation, embeddings and cloud sync require their respective services. Provider fees may apply. PDF reading and library organization work independently.

## New in v0.3.0

- Unified library, discovery and reading workflow, with the initial dual-mode selection removed.
- Updated assistant layout, docking, composer controls and command guidance.
- Reorganized settings and onboarding that continues inside the reader.
- Refined PaperTable AI literature search, discovery and Markdown / math presentation.
- Isolated recording profiles, configurable backend ports and improved process management, preserving existing data locations.

See [CHANGELOG.md](CHANGELOG.md) for release history.

## Data and privacy

| System | Default data directory |
| --- | --- |
| macOS / Linux | `~/.paper_read_agent` |
| Windows | `%APPDATA%\PaperReadAgent` |

Override with `PAPER_AGENT_DATA_DIR`. Close the application and back up the entire directory before upgrades.

- Papers, PDFs, annotations, reports, sessions and indexes are stored locally.
- API keys and OAuth credentials are stored in the local SQLite database without OS keychain encryption. Protect your account and data directory.
- Cloud AI, translation, discovery and sync send relevant requests and context to the configured services.
- The backend defaults to `127.0.0.1:8765` and has no public-facing account or authentication system. Keep it private to your machine.
- Custom Skill scripts execute with your user permissions. Review code before granting trust.
- Verify AI conclusions and citations against the original papers.

See [SECURITY.md](SECURITY.md).

## Development

Use Node.js 22, Python 3.11 and npm. Desktop development additionally requires Rust stable and the [Tauri platform prerequisites](https://v2.tauri.app/start/prerequisites/).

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

In another terminal, run `npm run dev` and open <http://127.0.0.1:5173>. The health endpoint is <http://127.0.0.1:8765/health>.

For desktop development, run `npm run tauri:dev`. Tauri manages the backend and prefers the project's virtual environment. Set `PAPER_AGENT_PYTHON` to override the interpreter.

### Packaging

Build on the target operating system after installing the platform prerequisites.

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

The backend builder checks `/health` and `/settings`. Desktop bundles are written to `src-tauri/target/release/bundle/`. Pushing a `v*` tag triggers the [release workflow](.github/workflows/release.yml), which builds on macOS and Windows runners and publishes installers with SHA-256 checksums.

### Verification

```bash
npm run verify
# macOS / Linux
./.venv/bin/python -m pytest backend/tests -q
# Windows PowerShell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
cargo check --manifest-path src-tauri/Cargo.toml
```

For fictional demo fixtures, set a separate `PAPER_AGENT_DATA_DIR` and run `python -m backend.app.demo_data --reset`. Only `demo-fixture` records are reset. The macOS `.command` launchers provide separate recording profiles.

## Project structure

```text
src/                     React / TypeScript interface, PDF reader, assistant
backend/app/             FastAPI, SQLite, PDF parsing, discovery, sync, Agent
backend/tests/           Backend API and workflow tests
src-tauri/               Tauri 2 / Rust desktop shell and bundle configuration
scripts/                 Frozen backend builder and recording workspace
.github/workflows/       Cross-platform CI and installer publishing
docs/                    Screenshots, release notes and acceptance documents
```

The frontend talks to FastAPI over local HTTP / SSE. The backend uses PyMuPDF for parsing and connects to configured discovery and AI services. Tauri manages the window and backend lifecycle.

## Contributing and license

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Historical acceptance and integration notes are in [docs/](docs/). The current interface and this README describe the present workflow.

Licensed under [GNU AGPL-3.0](LICENSE), including the use of AGPL-licensed PyMuPDF. Comply with the license when using, modifying or distributing this project.

Copyright © 2026 HanWu0430
