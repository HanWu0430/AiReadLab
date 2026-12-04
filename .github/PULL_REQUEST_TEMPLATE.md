## 变更说明 / Summary

<!-- 简明说明本次 PR 解决的问题或新增的功能，并关联对应 Issue（如 Closes #12） -->

## 影响范围 / Impact

- [ ] 基础阅读模式（Basic Reading）
- [ ] 知识库研究模式（Knowledge Base Research）
- [ ] 前端 UI / PDF 阅读器
- [ ] 后端 API / 数据库结构
- [ ] AI Agent / Provider Hub / Custom Skills
- [ ] Tauri 桌面端 / 打包脚本
- [ ] 文档与测试

## 自测检查 / Verification Checklist

- [ ] 已运行 `npm run verify`（`typecheck` + `test:frontend` + `build`）且全部通过
- [ ] 已运行 `npm run smoke:web` 且通过
- [ ] 已运行 `pytest backend/tests -q` 且全部通过
- [ ] 若改动 `src-tauri/`，已运行 `cargo check` 且通过
- [ ] 确认未提交任何 API Key、OAuth 凭据、个人数据库、真实隐私路径或受版权限制的 PDF
- [ ] 如影响用户功能或配置，已同步更新 `README.md` / `README_EN.md` 或 `docs/`
- [ ] 确认提交内容遵循项目 [AGPL-3.0](LICENSE) 许可证
