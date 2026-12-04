# Mendeley 联动调研

更新时间：2026-06-09

本文档调研本系统后续能否与用户本地 Mendeley Reference Manager 中保存的论文数据联动。

## 1. 一句话结论

可以做 Mendeley 联动，但推荐优先采用“官方 API 同步 + 本地 PDF 缓存探测 + 手动导出兜底”的路线，不建议把新版 Mendeley Reference Manager 的本地数据库作为长期主同步接口。

原因：

1. Mendeley 官方 API 能访问文献、文件、批注、文件夹等核心对象。
2. API 需要 OAuth 授权，开发复杂度高于 Zotero 本地 SQLite 只读同步。
3. 本机新版 Mendeley Reference Manager 的本地数据结构存在 SQLite FTS、IndexedDB、PDF 缓存等多种存储，能读到部分索引和 PDF，但不如 Zotero SQLite 稳定、完整、公开。
4. Mendeley 官方导出支持 BibTeX、RIS、EndNote XML，但导出主要是元数据，PDF 不会直接导出。

## 2. 官方能力

官方 Mendeley API 文档显示：

- `GET https://api.mendeley.com/documents` 可以获取用户文献列表，支持分页、按更新时间增量获取。
- `GET https://api.mendeley.com/files` 可以获取用户库中的文件列表，支持按 `document_id` 过滤。
- `GET /files/{id}` 可以下载文件。
- `GET https://api.mendeley.com/annotations` 可以获取用户私有批注，支持按 `document_id`、`modified_since`、`deleted_since` 过滤。
- `GET https://api.mendeley.com/folders` 可以获取文件夹列表。
- `GET https://api.mendeley.com/folders/{id}/documents` 可以获取文件夹内文献 ID。
- API 授权走 OAuth 2.0，需要注册应用并处理 access token / refresh token。

参考：

- https://dev.mendeley.com/methods/
- https://dev.mendeley.com/reference/topics/
- https://dev.mendeley.com/overview/core_resources.html

## 3. 本机 Mendeley 数据探测

本机检测到 Mendeley Reference Manager 数据目录：

```text
C:\Users\<username>\AppData\Roaming\Mendeley Reference Manager
```

关键子目录：

```text
mrm\databases
userfiles
IndexedDB
Local Storage
```

只读检查结果：

```text
mrm\databases\<profile-uuid>.db
documents_fts_count: <N>
files_fts_count: <M>
userfiles PDF count: <M>
```

本地 SQLite 表主要是 FTS 索引：

```text
documents_fts
documents_fts_content
documents_fts_data
documents_fts_docsize
documents_fts_idx
files_fts
files_fts_content
files_fts_data
files_fts_docsize
files_fts_idx
```

能从这些表判断本地有文献索引和 PDF 全文索引，但它不是官方承诺的数据接口。直接解析这些表可能遇到版本变化、字段不完整、附件映射不稳定、批注缺失等问题。

## 4. 可行方案对比

### 方案 A：官方 API 同步

推荐程度：高。

可同步内容：

- 文献元数据。
- 作者、年份、DOI、来源、摘要等字段。
- PDF 文件引用和下载。
- 批注、高亮、页码坐标。
- 文件夹/集合。
- 增量同步。

优点：

- 接口公开，长期稳定性最好。
- 能拿到批注和文件夹关系。
- 能做增量同步。

缺点：

- 需要用户登录 Mendeley/Elsevier 账号授权。
- 需要注册 Mendeley API 应用。
- 不是纯本地，需要网络。
- OAuth 和 token 存储会增加工程复杂度。

适合做成正式 Mendeley 集成。

### 方案 B：本地缓存只读导入

推荐程度：中低，只适合作为“实验性本地导入”。

可同步内容：

- 本机缓存里的部分文献索引。
- 本机缓存里的 PDF 文件。
- 部分全文索引。

优点：

- 不需要登录和网络。
- 可以快速把本机已有 PDF 拉进系统。

缺点：

- 新版 Mendeley 本地结构不是稳定公开接口。
- 批注不一定完整可读。
- 文献和 PDF 的映射可能需要额外推断。
- 未来 Mendeley 更新后可能失效。

适合作为后备能力，不适合作为主路线。

### 方案 C：手动导出导入

推荐程度：中，适合先做兜底。

官方支持导出：

- BibTeX `.bib`
- RIS `.ris`
- EndNote XML `.xml`

限制：

- 导出主要包含参考文献元数据。
- PDF 只会被引用，不会直接导出。

本项目当前已经支持 BibTeX / RIS / CSL JSON 导入，可先复用已有导入能力。后续可补 EndNote XML 导入。

## 5. 推荐产品策略

短期不建议马上投入 Mendeley 深度联动。核心开发优先级仍应聚焦于主干闭环：

```text
Zotero 同步体验完善 -> PDF 高亮回显 -> 论文详情编辑 + 阅读状态 -> 报告版本管理
```

Mendeley 适合放在第二阶段“完善 Zotero 和文献库闭环”的后半段，作为“多文献管理器接入”能力。

建议拆成三步：

1. 增加“从 Mendeley 导出的 BibTeX/RIS 导入”说明和入口文案。
2. 增加实验性的本地 Mendeley PDF 缓存扫描，只导入 PDF 文件，不承诺完整元数据和批注。
3. 正式接入 Mendeley API，支持 OAuth、文献、PDF、批注、文件夹同步。

## 6. 建议数据模型扩展

现有 `papers.source` 可以新增：

```text
mendeley
mendeley-local
mendeley-export
```

现有 `external_key` 可保存：

```text
mendeley:{document_id}
```

`paper_files.source` 可保存：

```text
mendeley-api
mendeley-cache
```

批注可继续进入现有 `annotations` 表，`source` 保存：

```text
mendeley
```

文件夹可以映射到现有 `collections`。

标签可以映射到现有 `tags`。

## 7. 当前实现状态

已完成：

1. 后端新增 Mendeley Reference Manager 本地缓存检测接口。
2. 后端新增 Mendeley 本地缓存只读导入接口。
3. 设置页新增 Mendeley 数据目录检测和本地缓存导入入口。
4. 后端新增 Mendeley OAuth 授权骨架：
   - `GET /mendeley/oauth/status`
   - `POST /mendeley/oauth/connect`
   - `GET /mendeley/oauth/callback`
   - `POST /mendeley/oauth/disconnect`
5. 设置页新增 Mendeley OAuth Client ID、Client Secret、Redirect URI 配置入口。
6. 本地缓存探测与只读导入已完成冒烟验证，当前实现只读 Mendeley 本地缓存，不写回 Mendeley。

2026-06-09 追加实现：

1. 后端已新增 Mendeley 官方 API 同步模块 `backend/app/mendeley_api.py`。
2. 已新增 `POST /mendeley/sync`，支持：
   - `/documents` 文献元数据同步。
   - `/files` 文件引用同步。
   - `/annotations` 批注同步。
   - `/folders` 和 `/folders/{id}/documents` 文件夹关系同步。
   - 可选调用 `/files/{id}` 下载 PDF 到本机应用目录。
3. 前端设置页已新增“同步官方库”按钮，以及“同步官方库时同时下载 PDF”选项。
4. 论文列表已新增来源筛选，并区分 `mendeley-local` 和 `mendeley-api`。
5. 真实云端同步前需先在设置页配置 Mendeley OAuth Client ID / Client Secret，再点击“OAuth 连接”完成 Mendeley 登录回调。
6. 新增测试 `backend/tests/test_mendeley_api.py`，用 `httpx.MockTransport` 覆盖文献、文件、批注、文件夹导入。

## 8. 结论

Mendeley 联动可行，但工程路线应该分层：

1. 最稳正式方案：Mendeley 官方 API。
2. 最快可用兜底：用户从 Mendeley 导出 BibTeX/RIS，然后导入本系统。
3. 本机增强方案：扫描 Mendeley 本地 `userfiles` PDF 缓存，但只作为辅助，不作为主同步来源。

因此后续可以支持 Mendeley，但不应取代当前 Zotero 优先路线。
