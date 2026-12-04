# Security Policy / 安全政策

## 本地单用户威胁模型

**AiReadLab（艾瑞德）** 设计为**本地优先（Local-First）的单用户桌面研究工具**，而非面向多用户或公网暴露的 Web 服务：

- 本地 FastAPI 后端默认仅监听回环地址 `127.0.0.1:8765`，不包含账号体系或网络鉴权。
- 为兼容本地 Vite 开发服务及 Tauri WebView，后端 CORS 允许本机 `127.0.0.1` / `localhost` 端口和 `tauri://localhost` 来源访问。
- **请勿将本地后端绑定到 `0.0.0.0` 或通过反向代理/内网穿透暴露到局域网及公网。**

## 凭据与本地数据存储

- 文献数据、批注、报告、知识块、向量索引以及 **API Key、Embedding Key、Mendeley Client Secret / OAuth Token** 均仅保存在本地数据目录的 SQLite 数据库中：
  - macOS / Linux：`~/.paper_read_agent`
  - Windows：`%APPDATA%\PaperReadAgent`
- 当前版本刻意不依赖操作系统钥匙串（避免桌面端在未响应授权弹窗时卡死后端），因此请妥善保护本机系统账户与上述数据目录权限，切勿将数据库文件上传到公开仓库或网盘。
- 后端公开配置接口不会回显密钥明文，错误日志也会对常见密钥格式（如 `sk-...`）做脱敏处理。

## 自定义 Skill 脚本执行安全

AiReadLab 支持用户导入包含自定义脚本工具（`python` / `sh` / `node` / `executable`）的第三方 Skill：

- 任意包含可执行代码的 Skill 默认处于**未信任**状态，必须由用户在界面中查看源码并显式确认免责声明后才可运行。
- 每次执行前，后端都会重新计算 Skill 目录的 **SHA-256 代码指纹**；若脚本在信任后于磁盘上被修改，会立即拒绝执行并要求重新审核。
- 脚本路径受相对路径越界校验保护，并受超时限制约束；但脚本运行在当前用户权限下，**请仅信任来源可靠且你已审阅过源码的 Skill**。

## 报告安全漏洞

如果你发现了潜在的安全漏洞（例如路径遍历、命令注入、XSS、凭据泄漏或权限越界）：

1. **请勿在公开 Issue 中直接披露可利用细节。**
2. 推荐通过 GitHub 的 [Private Vulnerability Reporting](https://github.com/HanWu0430/AiReadLab/security/advisories/new) 提交私密报告。
3. 也可以通过邮件联系维护者：`1045404357@qq.com`（标题请注明 `[Security] AiReadLab`）。

请尽量附上复现步骤、影响范围和环境信息，我们会在确认后尽快评估并发布修复。
