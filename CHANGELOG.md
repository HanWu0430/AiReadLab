# Changelog

All notable changes to **AiReadLab (艾瑞德)** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.3] - 2026-12-28

### Added

- Agent deep thinking toggle (`auto`/`on`/`off`) with live `reasoning_delta` streaming, persistent reasoning storage, `<think>`/provider parameter normalization, automatic fallback when unsupported by strict endpoints, and collapsible thinking blocks in message threads.
- Dedicated translation model slot (`routing.translation`) in Settings **Tier Routing** (defaulting to the `fast` tier when unset), with fallback resolution on selection translation endpoints and unified dirty-state saving from the Settings footer.
- Live PDF annotation position verification and automatic re-anchoring via PDFium text search (`fileHash` tracking on new highlights/snapshots, automatic relocation for moved passages, and `位置已过期` / `已重定位` sidebar badges).
- GFM pipe table and horizontal rule (`---`) rendering support inside `MarkdownContent` for AI assistant responses and PaperTable outputs.

### Changed

- Enabled SQLite WAL mode with a 30-second busy timeout (`busy_timeout = 30000`) and added 15-second SSE keepalive heartbeats plus explicit backend turn cancellation (`POST /agent/sessions/{session_id}/cancel`) and orphaned streaming-state healing.

### Fixed

- Cleared streaming spinners immediately and preserved user prompts/error details when stopping generation or when an SSE turn fails before persistence.
- Prevented stale or mismatched-PDF annotation rectangles from highlighting unrelated text, and warned users clearly when jumping to stale annotations.
- Fixed clicking "编辑详情" in the PDF floating popover so the right assistant panel exits focus/collapsed mode, stays visible past active search/color filters, and scrolls the edit form into view.

## [0.3.2] - 2026-12-18

### Added

- Expanded sanitized AI configuration export/import (`version: 2`) to include Embedding, Reranker, and default translation language settings alongside provider channels and tier routing, while excluding all API keys; importing automatically refreshes the Settings dialog state.

### Changed

- Redesigned the Settings **AI Services** and **Tier Routing** sections into dedicated cards with integrated default translation language controls, a structured tier routing table, and responsive layout polish.
- Improved PDF reader responsive layout and toolbar wrapping with container-query popover guards and viewport media queries to prevent overlapping panels when zooming or resizing.

### Fixed

- Suppressed the extra Windows console window in release Tauri desktop builds (`windows_subsystem = "windows"`) and added `CREATE_NO_WINDOW` when spawning skill script subprocesses on Windows.

## [0.3.1] - 2026-12-17

### Added

- Interactive Supademo walkthrough section and cover preview in Chinese and English READMEs.
- Direct **Download arXiv PDF** action button on the empty PDF reader placeholder when a paper has an `arxiv_id`.

### Fixed

- Improved OpenAlex, Crossref, Semantic Scholar, and arXiv PDF URL resolution: inspect `locations[*].pdf_url`, `.pdf`-ending `open_access.oa_url` / `landing_page_url`, and `ids.arxiv`, with automatic `arxiv_id` PDF fallback and cross-source field merging during deduplication.
- Removed the `source == "arxiv"` restriction for PaperTable arXiv PDF fallbacks, hydrated missing `pdfUrl` on saved PaperTable rows, and updated the inline PaperTable bookmark action to download PDFs automatically when available.
- Added multi-URL fallback, `%PDF-` magic-header validation (preventing HTML paywall pages from being saved as PDFs), and rollback of newly created paper rows if a PDF-required discovery import fails.
- Sealed and verified macOS app resources with ad-hoc signing before DMG packaging.

## [0.3.0] - 2026-12-16

### Added

- Independent macOS recording profiles with configurable frontend/backend ports and separate application data.
- AI assistant composer controls, academic command guidance, empty states and expanded UI regression coverage.
- Current interface screenshots captured from fictional demo data, plus rewritten Chinese and English READMEs.

### Changed

- Unified library, discovery, PDF reading and cross-paper research, removing the initial dual-workspace mode selection and knowledge-mode gating.
- Refreshed assistant docking, sessions, reader integration, settings organization and quick/full onboarding.
- Refined PaperTable AI literature search, discovery, Markdown and LaTeX presentation.
- Improved backend port validation, dedicated recording backend startup and desktop process handling.
- Synchronized desktop version metadata and refreshed cross-platform release notes and packaging verification.

## [0.2.0] - 2026-12-14

### Added

- **Cross-Platform Desktop Installers & Release Pipeline**: Automated GitHub Actions release workflow (`.github/workflows/release.yml`) building standalone **macOS (Apple Silicon `.dmg`)** and **Windows (`x64` NSIS `-setup.exe`)** installers with the PyInstaller Python backend sidecar embedded, plus Windows `CREATE_NO_WINDOW` background launch support.
- **LaTeX Math Rendering (KaTeX)**: Rendered inline and display LaTeX mathematical formulas in AI Agent replies, pre-read cards, and reading reports.
- **RAG Engine Phase 1–3 Upgrades (`backend/app/rag.py`)**:
  - Page-exact chunking with contextual paper/section headers and enhanced bilingual (English/Chinese) + PDF TOC section extraction.
  - Reciprocal Rank Fusion (RRF) hybrid retrieval, single-paper cross-lingual Agent search, and chunk context expansion tools.
  - Configurable Reranker provider support in Settings with isolated secret storage and live connectivity testing.
- **Expanded Academic Skills & Agent Tools**: Built-in `/compare` (cross-paper comparison matrix) and `/scout` (deduplicated literature scouting) slash skills alongside expanded paper/knowledge/write tools.

## [0.1.0] - 2026-12-04

### Added

- **Dual Workspace Modes**: Instant switching between *Basic Reading* and *Knowledge Base Research* without deleting papers, annotations, or existing indexes.
- **Paper Discovery**: Aggregated discovery across arXiv, OpenAlex, Semantic Scholar, and Crossref with saved topics, candidate pool curation, duplicate detection, and Markdown/CSV export.
- **Library Management & Sync**: Local PDF / DOI / arXiv / BibTeX / RIS / CSL JSON import, read-only Zotero SQLite sync, Mendeley local cache import, Mendeley OAuth API sync (metadata, files, folders, annotations), file health checks, batch edits, and metadata enrichment.
- **EmbedPDF Deep Reader**: Upgraded PDF reader powered by `@embedpdf/engine` + `@embedpdf/react` (WebAssembly) with multi-tab reading, continuous/single-page views, wheel zoom, rotation, outline, thumbnails, bookmarks, full-text search, fluorescent highlight palette, quick selection toolbar, streaming translation, and citation jumping.
- **AI Agent, Provider Hub & Custom Skills**:
  - Floating AI Agent drawer with multi-turn sessions, streaming responses, tool execution, and interactive action confirmation cards.
  - Multi-provider **Provider Hub** with presets (OpenAI, DeepSeek, Qwen/DashScope, Zhipu GLM, Moonshot/Kimi, SiliconFlow, custom OpenAI-compatible gateways, local Ollama) and `fast / balanced / reasoning` tier routing with fallback.
  - Built-in academic slash skills (`/digest`, `/deepread`, `/notes`) plus importable custom Skills with source inspection and SHA-256 code-fingerprint trust verification.
- **Pre-read Cards & Reading Reports**: Customizable Markdown templates with prompt/evidence validation, version history, restore, and final draft locking.
- **Optional Knowledge Base & Research Topics**: Traceable knowledge chunks, independent Embedding configuration, keyword/semantic/hybrid search, library-wide Q&A progress tracking, and topic workspaces.
- **Desktop Packaging & Quality Infrastructure**: Tauri 2 desktop shell, PyInstaller sidecar packaging script (`scripts/build_backend.py`), local demo dataset seeder (`backend.app.demo_data`), GitHub Actions CI, and 220+ automated frontend/backend tests.

### License

- Released under **GNU Affero General Public License v3.0 (AGPL-3.0)**.
