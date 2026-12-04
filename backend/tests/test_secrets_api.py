from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app import main as main_module
from backend.app.database import connect, get_setting, init_db, upsert_setting
from backend.app.secrets import SECRETS_SETTING_KEY, get_secret, set_secret


def _start(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    return TestClient(main_module.app)


def _secrets_store() -> dict:
    with connect() as conn:
        value = get_setting(conn, SECRETS_SETTING_KEY, {})
    return value if isinstance(value, dict) else {}


def test_secrets_are_stored_locally_and_kept_out_of_public_settings(tmp_path, monkeypatch):
    with _start(tmp_path, monkeypatch) as client:
        saved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "apiKey": "sk-secret-abc",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingApiKey": "embed-secret",
                "embeddingModel": "bge-m3",
                "mendeleyClientId": "client-id",
                "mendeleyClientSecret": "client-secret",
            },
        )
        assert saved.status_code == 200
        body = saved.json()
        assert body["secretsBackend"] == "database"
        assert body["apiKeySet"] is True
        assert body["embeddingApiKeySet"] is True
        assert body["mendeleyClientSecretSet"] is True
        assert body["mendeleyClientIdSet"] is True
        assert "apiKey" not in body
        assert "embeddingApiKey" not in body
        assert "mendeleyClientSecret" not in body
        assert "mendeleyClientId" not in body

    with connect() as conn:
        llm = get_setting(conn, "llm", {})
        embedding = get_setting(conn, "embedding", {})
        integrations = get_setting(conn, "integrations", {})
    assert "apiKey" not in llm
    assert "embeddingApiKey" not in embedding
    assert "mendeleyClientSecret" not in integrations
    assert integrations["mendeleyClientId"] == "client-id"

    store = _secrets_store()
    assert store["apiKey"] == "sk-secret-abc"
    assert store["embeddingApiKey"] == "embed-secret"
    assert store["mendeleyClientSecret"] == "client-secret"


def test_legacy_inline_plaintext_is_adopted_and_scrubbed(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    init_db()
    with connect() as conn:
        upsert_setting(conn, "llm", {"apiKey": "legacy-llm", "model": "legacy-model"})
        upsert_setting(conn, "embedding", {"embeddingApiKey": "legacy-embed"})
        upsert_setting(conn, "integrations", {"mendeleyClientSecret": "legacy-mendeley"})
        upsert_setting(
            conn,
            "mendeley_oauth",
            {"accessToken": "legacy-access", "refreshToken": "legacy-refresh", "expiresAt": "2026-09-01T00:00:00+00:00"},
        )

    with TestClient(main_module.app) as client:
        settings = client.get("/settings").json()
        oauth = client.get("/mendeley/oauth/status").json()

    assert settings["apiKeySet"] is True
    assert settings["embeddingApiKeySet"] is True
    assert settings["mendeleyClientSecretSet"] is True
    assert settings["secretsBackend"] == "database"
    assert oauth["connected"] is True
    assert oauth["hasClientSecret"] is True

    store = _secrets_store()
    assert store["apiKey"] == "legacy-llm"
    assert store["embeddingApiKey"] == "legacy-embed"
    assert store["mendeleyClientSecret"] == "legacy-mendeley"
    assert store["mendeleyAccessToken"] == "legacy-access"
    assert store["mendeleyRefreshToken"] == "legacy-refresh"

    with connect() as conn:
        llm = get_setting(conn, "llm", {})
        embedding = get_setting(conn, "embedding", {})
        integrations = get_setting(conn, "integrations", {})
        oauth_record = get_setting(conn, "mendeley_oauth", {})
    assert "apiKey" not in llm
    assert "embeddingApiKey" not in embedding
    assert "mendeleyClientSecret" not in integrations
    assert "accessToken" not in oauth_record
    assert "refreshToken" not in oauth_record
    assert oauth_record.get("expiresAt") == "2026-09-01T00:00:00+00:00"
    assert llm["model"] == "legacy-model"


def test_empty_secret_keeps_previous_stored_value(tmp_path, monkeypatch):
    with _start(tmp_path, monkeypatch) as client:
        first = client.post("/settings/llm", json={"apiKey": "sk-first"})
        assert first.status_code == 200
        preserved = client.post("/settings/llm", json={"apiKey": ""})
        assert preserved.status_code == 200
        assert preserved.json()["apiKeySet"] is True

    assert _secrets_store()["apiKey"] == "sk-first"


def test_mendeley_disconnect_clears_stored_credentials(tmp_path, monkeypatch):
    with _start(tmp_path, monkeypatch) as client:
        saved = client.post(
            "/settings/llm",
            json={"mendeleyClientId": "cid", "mendeleyClientSecret": "csecret"},
        )
        assert saved.status_code == 200
        assert set_secret("mendeleyAccessToken", "at") is True
        assert set_secret("mendeleyRefreshToken", "rt") is True
        with connect() as conn:
            upsert_setting(
                conn,
                "mendeley_oauth",
                {"tokenType": "bearer", "expiresAt": "2026-09-01T00:00:00+00:00"},
            )

        status = client.get("/mendeley/oauth/status").json()
        assert status["connected"] is True

        disconnected = client.post("/mendeley/oauth/disconnect")
        assert disconnected.status_code == 200
        assert disconnected.json()["connected"] is False
        assert client.get("/mendeley/oauth/status").json()["connected"] is False

    store = _secrets_store()
    assert "mendeleyAccessToken" not in store
    assert "mendeleyRefreshToken" not in store
    # The configured client secret is a credential, not a session, and survives disconnect.
    assert store["mendeleyClientSecret"] == "csecret"


def test_llm_test_payload_reads_saved_key_from_local_store(tmp_path, monkeypatch):
    with _start(tmp_path, monkeypatch) as client:
        saved = client.post("/settings/llm", json={"apiKey": "sk-saved-key", "model": "saved"})
        assert saved.status_code == 200
        settings = main_module._settings_for_llm_test(main_module.LLMTestPayload(model="new-model"))
    assert settings["apiKey"] == "sk-saved-key"
    assert get_secret("apiKey") == "sk-saved-key"
