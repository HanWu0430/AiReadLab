from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient


def _make_code_skill_zip(skill_id: str, script_body: str) -> bytes:
    skill_md = f"""---
id: {skill_id}
name: 自定义指标计算器
description: 通过自定义 Python 脚本计算论文实验增益指标。
version: 1.0.0
author: user
scopes: [paper, global]
requires_knowledge_mode: false
slash: /metriccalc
quick_action: true
tool_groups: [paper_read]
custom_tools:
  - name: calc_gain
    description: 计算 baseline 与 method 的百分比增益
    runtime: python
    entry: scripts/calc.py
    timeout_sec: 15
    parameters:
      type: object
      properties:
        baseline: {{ type: number }}
        method: {{ type: number }}
      required: [baseline, method]
---

# 指令
使用 `calc_gain` 计算增益并向用户汇报结果。
"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{skill_id}/SKILL.md", skill_md)
        zf.writestr(f"{skill_id}/scripts/calc.py", script_body)
    return buf.getvalue()


def test_declarative_skill_crud_override_reset_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        listed = client.get("/agent/skills").json()
        ids = [s["id"] for s in listed["items"]]
        assert "paper-quick-digest" in ids
        assert "cross-paper-compare" in ids
        assert len(ids) >= 5

        # Validation catches malformed frontmatter & path traversal
        bad_val = client.post("/agent/skills/validate", json={"rawMarkdown": "no frontmatter"}).json()
        assert bad_val["ok"] is False
        assert bad_val["errors"]

        traversal_md = """---
id: bad-path-skill
name: Bad
description: test
scopes: [global]
custom_tools:
  - name: bad_tool
    runtime: python
    entry: ../outside.py
---
Body
"""
        trav_val = client.post("/agent/skills/validate", json={"rawMarkdown": traversal_md}).json()
        assert trav_val["ok"] is False
        assert any("相对路径" in e or "越界" in e for e in trav_val["errors"])

        # Create custom declarative skill
        custom_md = """---
id: my-lit-check
name: 文献核查清单
description: 检查论文的方法与实验完整性。
scopes: [paper]
slash: /litcheck
tool_groups: [paper_read]
---

请检查论文方法与实验完整性。
"""
        created = client.post("/agent/skills", json={"rawMarkdown": custom_md})
        assert created.status_code == 200
        assert created.json()["source"] == "user"
        assert created.json()["hasCode"] is False
        assert created.json()["trustStatus"] == "not_required"

        # Override built-in skill and reset back to default
        override_md = """---
id: paper-quick-digest
name: 我的定制速览
description: 定制版速览
scopes: [paper]
slash: /digest
tool_groups: [paper_read]
---

定制速览流程。
"""
        overridden = client.put("/agent/skills/paper-quick-digest", json={"rawMarkdown": override_md})
        assert overridden.status_code == 200
        assert overridden.json()["source"] == "user_override"
        assert overridden.json()["name"] == "我的定制速览"

        reset_res = client.post("/agent/skills/paper-quick-digest/reset")
        assert reset_res.status_code == 200
        assert reset_res.json()["source"] == "builtin"
        assert reset_res.json()["name"] == "论文快速速览"

        # Toggle & delete custom skill
        toggled = client.patch("/agent/skills/my-lit-check/toggle", json={"enabled": False})
        assert toggled.status_code == 200
        assert toggled.json()["enabled"] is False
        assert client.delete("/agent/skills/my-lit-check").status_code == 200


def test_code_skill_package_import_trust_tamper_detection_and_execution(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest

    calc_script = """import json, sys
req = json.load(sys.stdin)
args = req.get("arguments", {})
b = float(args.get("baseline", 1))
m = float(args.get("method", 1))
gain = round((m - b) / b * 100.0, 2)
print(json.dumps({"ok": True, "summary": f"增益 +{gain}%", "data": {"gainPercent": gain}}))
"""
    zip_bytes = _make_code_skill_zip("metric-calc", calc_script)

    with TestClient(main_module.app) as client:
        # 1. Import code-bearing skill package -> defaults to untrusted
        imp = client.post(
            "/agent/skills/import",
            files={"file": ("metric-calc.zip", zip_bytes, "application/zip")},
        )
        assert imp.status_code == 200
        skill = imp.json()
        assert skill["id"] == "metric-calc"
        assert skill["hasCode"] is True
        assert skill["trustStatus"] == "untrusted"
        assert "scripts/calc.py" in skill["codeFiles"]

        # 2. Untrusted skill cannot be invoked via slash command
        sess = client.post("/agent/sessions", json={"scopeType": "global", "approvalMode": "full_auto"}).json()
        blocked = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "/metriccalc baseline=80 method=92"},
        )
        assert "尚未信任" in blocked.text

        # 3. Preview code files & disclaimer
        files_res = client.get("/agent/skills/metric-calc/files")
        assert files_res.status_code == 200
        files_data = files_res.json()
        assert "免责声明" in files_data["disclaimer"]
        script_entry = next(f for f in files_data["files"] if f["path"] == "scripts/calc.py")
        assert "gainPercent" in script_entry["content"]

        # 4. Trust requires acceptedDisclaimer=True
        reject_trust = client.post("/agent/skills/metric-calc/trust", json={"acceptedDisclaimer": False})
        assert reject_trust.status_code == 400

        trusted = client.post("/agent/skills/metric-calc/trust", json={"acceptedDisclaimer": True})
        assert trusted.status_code == 200
        assert trusted.json()["trustStatus"] == "trusted"

        # 5. Execute trusted script tool automatically in full_auto mode
        call_count = {"n": 0}

        async def fake_llm(settings, messages, tools=None, tool_mode="auto"):
            call_count["n"] += 1
            if call_count["n"] == 1:
                tool_names = [t["function"]["name"] for t in (tools or [])]
                assert "calc_gain" in tool_names
                yield LLMTurnResult(
                    content="",
                    tool_calls=[
                        ToolCallRequest(
                            id="call_calc",
                            name="calc_gain",
                            arguments={"baseline": 80, "method": 92},
                            raw_arguments='{"baseline": 80, "method": 92}',
                        )
                    ],
                    provider="test",
                    model="mock",
                )
                return
            tool_outputs = [m["content"] for m in messages if m.get("role") == "tool"]
            assert any("15.0" in out for out in tool_outputs)
            yield LLMDeltaEvent(text="方法相对基线提升了 15.0%。")
            yield LLMTurnResult(content="方法相对基线提升了 15.0%。", tool_calls=[], provider="test", model="mock")

        monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_llm)

        run_res = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "/metriccalc baseline=80 method=92"},
        )
        assert run_res.status_code == 200
        assert "action_executed" in run_res.text
        assert "15.0%" in run_res.text

        # 6. Tampering with scripts/calc.py on disk automatically invalidates trust
        script_disk_path = tmp_path / "app" / "skills" / "metric-calc" / "scripts" / "calc.py"
        script_disk_path.write_text(calc_script + "\n# tampered\n", encoding="utf-8")

        reloaded = client.get("/agent/skills").json()
        tampered_skill = next(s for s in reloaded["items"] if s["id"] == "metric-calc")
        assert tampered_skill["trustStatus"] == "modified"

        blocked_after_tamper = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "/metriccalc baseline=80 method=92"},
        )
        assert "尚未信任" in blocked_after_tamper.text or "已变更" in blocked_after_tamper.text

        # 7. Path traversal ZIP is rejected
        bad_zip_buf = io.BytesIO()
        with zipfile.ZipFile(bad_zip_buf, "w") as zf:
            zf.writestr("../escape.py", "print(1)")
            zf.writestr("SKILL.md", "---\nid: evil\nname: evil\n---\nbody")
        bad_imp = client.post(
            "/agent/skills/import",
            files={"file": ("evil.zip", bad_zip_buf.getvalue(), "application/zip")},
        )
        assert bad_imp.status_code == 400
