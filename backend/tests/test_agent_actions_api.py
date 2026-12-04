from __future__ import annotations

import json

from fastapi.testclient import TestClient


def _extract_events(raw_text: str) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            out.append((event_name, json.loads("\n".join(data_lines))))
    return out


def test_write_actions_confirm_mode_vs_auto_write_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest

    with TestClient(main_module.app) as client:
        imp = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{act1, title={Action Policy Paper}, author={Grace Hopper}, year={2026}, abstract={Test actions.}}",
            },
        )
        assert imp.status_code == 200
        paper_id = client.get("/papers", params={"query": "Action Policy Paper"}).json()[0]["id"]

        # Seed an initial report so we verify snapshot preservation before agent edit
        save_init = client.put(
            f"/papers/{paper_id}/report/reading_report",
            json={"content": "# 原始手写报告\n\n用户手写结论。"},
        )
        assert save_init.status_code == 200

        # ---- Case 1: confirm mode (default) -> proposal only, DB untouched until confirm ----
        state = {"step": 0}

        async def fake_llm_confirm(settings, messages, tools=None, tool_mode="auto"):
            state["step"] += 1
            if state["step"] == 1:
                yield LLMTurnResult(
                    content="",
                    tool_calls=[
                        ToolCallRequest(
                            id="call_rep",
                            name="edit_report_draft",
                            arguments={
                                "paper_id": paper_id,
                                "kind": "reading_report",
                                "mode": "append",
                                "content": "## Agent 补充局限\n需要更多基准验证。",
                            },
                            raw_arguments="{}",
                        )
                    ],
                    provider="test",
                    model="mock",
                )
                return
            yield LLMDeltaEvent(text="已生成写入阅读报告的操作提案，请确认。")
            yield LLMTurnResult(content="已生成写入阅读报告的操作提案，请确认。", tool_calls=[], provider="test", model="mock")

        monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_llm_confirm)

        # Seed a custom skill with report_propose or use annotation-organizer for write test
        custom_rep = client.post(
            "/agent/skills",
            json={
                "rawMarkdown": "---\nid: custom-report-writer\nname: Custom Report\ndescription: test\nscopes: [paper]\ntool_groups: [paper_read, report_propose]\n---\nWrite report.\n"
            },
        )
        assert custom_rep.status_code == 200

        sess_confirm = client.post(
            "/agent/sessions",
            json={"scopeType": "paper", "scopeId": paper_id, "approvalMode": "confirm"},
        ).json()
        resp1 = client.post(
            f"/agent/sessions/{sess_confirm['id']}/turns/stream",
            json={"input": "帮我补充一段局限分析到报告", "skillId": "custom-report-writer"},
        )
        assert resp1.status_code == 200
        events1 = _extract_events(resp1.text)
        proposals = [d for name, d in events1 if name == "action_proposal"]
        assert len(proposals) == 1
        proposal_id = proposals[0]["id"]
        assert proposals[0]["status"] == "pending"

        # Before confirm, original report is untouched
        paper_before = client.get(f"/papers/{paper_id}").json()
        assert "Agent 补充局限" not in paper_before["reports"]["reading_report"]["content"]

        # Confirm proposal -> appends cleanly AND snapshots previous report
        confirmed = client.post(f"/agent/actions/{proposal_id}/confirm")
        assert confirmed.status_code == 200
        assert confirmed.json()["status"] == "applied"

        paper_after = client.get(f"/papers/{paper_id}").json()
        report_text = paper_after["reports"]["reading_report"]["content"]
        assert "用户手写结论" in report_text
        assert "Agent 补充局限" in report_text

        versions = client.get(f"/papers/{paper_id}/report/reading_report/versions").json()
        assert any(v["reason"] == "before_agent_edit" for v in versions)

        # Idempotent second confirm does not duplicate text
        confirmed_again = client.post(f"/agent/actions/{proposal_id}/confirm")
        assert confirmed_again.status_code == 200
        paper_after_dup = client.get(f"/papers/{paper_id}").json()
        assert paper_after_dup["reports"]["reading_report"]["content"] == report_text

        # ---- Case 2: auto_write mode -> executes directly without confirmation ----
        state2 = {"step": 0}

        async def fake_llm_auto(settings, messages, tools=None, tool_mode="auto"):
            state2["step"] += 1
            if state2["step"] == 1:
                yield LLMTurnResult(
                    content="",
                    tool_calls=[
                        ToolCallRequest(
                            id="call_ann",
                            name="save_annotation",
                            arguments={
                                "paper_id": paper_id,
                                "text": "Key finding on page 3",
                                "note": "Auto-saved by agent",
                                "page_number": 3,
                            },
                            raw_arguments="{}",
                        )
                    ],
                    provider="test",
                    model="mock",
                )
                return
            yield LLMDeltaEvent(text="已自动保存批注。")
            yield LLMTurnResult(content="已自动保存批注。", tool_calls=[], provider="test", model="mock")

        monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_llm_auto)

        sess_auto = client.post(
            "/agent/sessions",
            json={"scopeType": "paper", "scopeId": paper_id, "approvalMode": "auto_write"},
        ).json()
        resp2 = client.post(
            f"/agent/sessions/{sess_auto['id']}/turns/stream",
            json={"input": "记一条批注", "skillId": "paper-deep-read"},
        )
        assert resp2.status_code == 200
        events2 = _extract_events(resp2.text)
        executed = [d for name, d in events2 if name == "action_executed"]
        assert len(executed) == 1
        assert executed[0]["executionMode"] == "auto"
        assert executed[0]["status"] == "applied"

        # Annotation is already persisted in DB
        paper_final = client.get(f"/papers/{paper_id}").json()
        assert any(a["text"] == "Key finding on page 3" and a["note"] == "Auto-saved by agent" for a in paper_final["annotations"])
