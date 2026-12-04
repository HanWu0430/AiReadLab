from __future__ import annotations

from fastapi.testclient import TestClient


def test_pre_read_prompt_uses_stable_template(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: list[list[dict[str, str]]] = []

    async def fake_chat(settings, messages):
        captured.append(messages)
        return "# 预读卡片\n生成内容", "test", "template-model"

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Template Target}, abstract={A concise abstract.}}"},
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Template Target"}).json()[0]["id"]

        response = client.post(f"/papers/{paper_id}/pre-read")

    assert response.status_code == 200
    assert response.json()["reports"]["pre_read"]["provider"] == "test"
    system_prompt = captured[0][0]["content"]
    user_prompt = captured[0][1]["content"]
    assert "只根据提供的论文资料作答" in system_prompt
    assert "# 预读卡片" in user_prompt
    assert "## 8. 精读问题清单" in user_prompt
    assert "材料不足" in user_prompt


def test_reading_report_prompt_includes_annotation_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: list[list[dict[str, str]]] = []

    async def fake_chat(settings, messages):
        captured.append(messages)
        return "# 阅读报告\n生成内容", "test", "template-model"

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Evidence Target}, author={Ada Lovelace}, year={2026}}"},
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Evidence Target"}).json()[0]["id"]
        client.post(
            f"/papers/{paper_id}/annotations",
            json={
                "text": "important source passage",
                "translation": "重要原文段落",
                "note": "compare with baseline",
                "pageNumber": 3,
            },
        )

        response = client.post(f"/papers/{paper_id}/report")

    assert response.status_code == 200
    system_prompt = captured[0][0]["content"]
    user_prompt = captured[0][1]["content"]
    assert "必须区分论文原文证据、用户批注和你的推断" in system_prompt
    assert "# 阅读报告" in user_prompt
    assert "## 8. 我的批注证据" in user_prompt
    assert "## 用户批注证据" in user_prompt
    assert "页码：3" in user_prompt
    assert "用户笔记：compare with baseline" in user_prompt
    assert "重要原文段落" in user_prompt


def test_report_templates_can_be_customized_and_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: list[list[dict[str, str]]] = []

    async def fake_chat(settings, messages):
        captured.append(messages)
        return "# 自定义报告\n生成内容", "test", "template-model"

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        defaults = client.get("/settings/report-templates")
        assert defaults.status_code == 200
        assert "preReadTemplate" in defaults.json()

        saved = client.put(
            "/settings/report-templates",
            json={
                "preReadSystem": "CUSTOM PRE SYSTEM",
                "preReadTemplate": "# Custom Pre\nTitle must appear below:\n{paper_context}",
                "readingReportSystem": "CUSTOM REPORT SYSTEM",
                "readingReportTemplate": "# Custom Report\n{paper_context}\n--- evidence ---\n{annotation_evidence}",
            },
        )
        assert saved.status_code == 200
        assert saved.json()["preReadSystem"] == "CUSTOM PRE SYSTEM"

        imported = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Custom Template Target}, year={2026}}"},
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Custom Template Target"}).json()[0]["id"]
        client.post(
            f"/papers/{paper_id}/annotations",
            json={"text": "custom evidence passage", "note": "template note", "pageNumber": 7},
        )

        pre_read = client.post(f"/papers/{paper_id}/pre-read")
        report = client.post(f"/papers/{paper_id}/report")
        reset = client.post("/settings/report-templates/reset")

    assert pre_read.status_code == 200
    assert report.status_code == 200
    assert reset.status_code == 200
    assert captured[0][0]["content"] == "CUSTOM PRE SYSTEM"
    assert "# Custom Pre" in captured[0][1]["content"]
    assert "Custom Template Target" in captured[0][1]["content"]
    assert captured[1][0]["content"] == "CUSTOM REPORT SYSTEM"
    assert "# Custom Report" in captured[1][1]["content"]
    assert "页码：7" in captured[1][1]["content"]
    assert "template note" in captured[1][1]["content"]
    assert reset.json()["preReadSystem"] != "CUSTOM PRE SYSTEM"


def test_blank_report_template_fields_fall_back_to_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        response = client.put(
            "/settings/report-templates",
            json={
                "preReadSystem": "",
                "preReadTemplate": "   ",
                "readingReportSystem": "",
                "readingReportTemplate": "",
            },
        )

    assert response.status_code == 200
    assert "只根据提供的论文资料作答" in response.json()["preReadSystem"]
    assert "# 预读卡片" in response.json()["preReadTemplate"]
    assert "必须区分论文原文证据" in response.json()["readingReportSystem"]
    assert "# 阅读报告" in response.json()["readingReportTemplate"]


def test_report_template_validation_reports_warnings(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/report-templates/validate",
            json={
                "preReadSystem": "",
                "preReadTemplate": "# Custom pre-read {unknown_token}",
                "readingReportSystem": "Custom report system",
                "readingReportTemplate": "# Custom report {paper_context}",
            },
        )

    assert response.status_code == 200
    body = response.json()
    checks = {item["key"]: item for item in body["checks"]}
    assert body["ok"] is True
    assert body["summary"]["warning"] >= 3
    assert checks["preReadSystem.blank"]["status"] == "warning"
    assert checks["preReadTemplate.placeholder.paper_context"]["status"] == "warning"
    assert checks["readingReportTemplate.annotationEvidence"]["status"] == "warning"
    assert checks["preReadTemplate.unknownPlaceholder.unknown_token"]["status"] == "warning"


def test_report_prompt_preview_matches_template_context(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Prompt Preview Target}, author={Ada Lovelace}, year={2026}, abstract={Preview abstract.}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Prompt Preview Target"}).json()[0]["id"]
        client.post(
            f"/papers/{paper_id}/annotations",
            json={
                "text": "evidence passage",
                "translation": "证据段落",
                "note": "important",
                "pageNumber": 2,
            },
        )

        response = client.get(f"/papers/{paper_id}/report/reading_report/prompt-preview")

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "reading_report"
    assert "必须区分论文原文证据" in body["systemPrompt"]
    assert "# 阅读报告" in body["userPrompt"]
    assert "Prompt Preview Target" in body["userPrompt"]
    assert "用户批注证据" in body["userPrompt"]
    assert "evidence passage" in body["userPrompt"]
    assert body["stats"]["annotations"] == 1
    assert body["stats"]["hasAbstract"] is True
    assert body["stats"]["totalChars"] == body["stats"]["systemChars"] + body["stats"]["userChars"]
    checks = {item["key"]: item for item in body["checks"]}
    assert checks["prompt_length"]["status"] == "ok"
    assert checks["paper_context_placeholder"]["status"] == "ok"
    assert checks["annotation_placeholder"]["status"] == "ok"
    assert checks["annotation_evidence"]["status"] == "ok"


def test_report_prompt_preview_warns_about_template_and_material_gaps(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        client.put(
            "/settings/report-templates",
            json={
                "preReadSystem": "Custom system",
                "preReadTemplate": "# Custom pre-read without context",
                "readingReportSystem": "Custom report system",
                "readingReportTemplate": "# Custom report without placeholders",
            },
        )
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Prompt Gap Target}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Prompt Gap Target"}).json()[0]["id"]

        response = client.get(f"/papers/{paper_id}/report/reading_report/prompt-preview")

    assert response.status_code == 200
    body = response.json()
    checks = {item["key"]: item for item in body["checks"]}
    assert checks["paper_context_placeholder"]["status"] == "warning"
    assert checks["annotation_placeholder"]["status"] == "warning"
    assert checks["material_readiness"]["status"] == "danger"
    assert checks["annotation_evidence"]["status"] == "warning"
    assert "Prompt Gap Target" in body["userPrompt"]
