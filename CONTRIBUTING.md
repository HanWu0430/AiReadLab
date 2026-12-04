# Contributing to AiReadLab (艾瑞德)

感谢你关注并愿意参与 **AiReadLab（艾瑞德）** 的共建！无论是 Bug 反馈、文档改进、测试补充还是新功能 PR，都非常欢迎。

## 开发环境准备

| 工具 | 要求 |
| --- | --- |
| Node.js | 18+（建议 20 LTS，附带 npm） |
| Python | 3.9+（推荐 3.11） |
| Rust | 仅在调试或构建 Tauri 桌面端时需要 |

在仓库根目录安装依赖：

```bash
# macOS / Linux
python3 -m venv .venv
./.venv/bin/python -m pip install -r backend/requirements.txt
npm ci
```

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm ci
```

## 项目目录概览

```text
AiReadLab/
├── src/                      # React 18 + TypeScript + Vite 前端
│   ├── components/           # 工作台、设置、PDF 阅读器 (@embedpdf)、Agent 抽屉与模型中心
│   └── lib/                  # API 客户端与纯逻辑工具/测试
├── backend/
│   ├── app/                  # FastAPI 本地后端、SQLite、发现、同步、PDF 解析、知识库
│   │   └── agent/            # AI Agent 运行时、多 Provider 路由、自定义 Skill 与工具注册
│   └── tests/                # pytest 后端接口与核心流程测试
├── src-tauri/                # Tauri 2 + Rust 桌面壳与后端 sidecar 生命周期管理
├── scripts/                  # PyInstaller 后端 sidecar 构建与冒烟脚本
└── docs/                     # 功能验收清单、UI 冒烟清单与调研文档
```

## 本地验证清单（提交 PR 前请务必运行）

前端类型检查、单元测试与生产构建：

```bash
npm run verify
npm run smoke:web
```

后端测试：

```bash
# macOS / Linux
./.venv/bin/python -m pytest backend/tests -q

# Windows PowerShell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
```

如果修改了 `src-tauri/` 下的 Rust 代码或配置：

```bash
cd src-tauri && cargo check
```

如需在不连接个人 Zotero/Mendeley 的情况下进行手工界面验收，可先生成演示数据并参考 [docs/UI-smoke-checklist.md](docs/UI-smoke-checklist.md)：

```bash
./.venv/bin/python -m backend.app.demo_data --reset
```

## 提交规范与原则

1. **兼顾双工作模式**：新增入口或修改交互时，请确认在“基础阅读”和“知识库研究”两种模式下均表现合理，不要在基础阅读模式泄露知识库/Embedding 强依赖。
2. **保持改动聚焦**：一个 PR 尽量聚焦一个明确目标，核心逻辑或 Bug 修复请附带对应的 `vitest` 或 `pytest` 用例。
3. **保护隐私与版权**：切勿提交真实 API Key、Mendeley OAuth Secret、本机绝对路径、个人文献数据库或受版权保护的 PDF 文件。
4. **同步文档**：涉及架构、配置项或用户可见行为的变更，请同步更新 `README.md`、`README_EN.md` 或 `docs/` 下对应说明。

## 许可证说明

本项目采用 **GNU Affero General Public License v3.0 (AGPL-3.0)** 开源。提交 Pull Request 即表示你同意自己的贡献同样以 [LICENSE](LICENSE) 中的 AGPL-3.0 条款发布。
