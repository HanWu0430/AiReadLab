from __future__ import annotations

import os
import secrets
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi.responses import HTMLResponse

from .database import connect, get_setting, upsert_setting
from .secrets import delete_secret, load_settings_with_secrets, set_secret


AUTH_URL = "https://api.mendeley.com/oauth/authorize"
TOKEN_URL = "https://api.mendeley.com/oauth/token"
DEFAULT_REDIRECT_URI = os.environ.get(
    "PAPER_AGENT_MENDELEY_REDIRECT_URI",
    "http://127.0.0.1:8765/mendeley/oauth/callback",
)


def status() -> dict[str, Any]:
    with connect() as conn:
        integrations = load_settings_with_secrets(conn, "integrations", {})
        token = load_settings_with_secrets(conn, "mendeley_oauth", {})
    return {
        "connected": bool(token.get("refreshToken")),
        "hasClientId": bool(integrations.get("mendeleyClientId")),
        "hasClientSecret": bool(integrations.get("mendeleyClientSecret")),
        "redirectUri": integrations.get("mendeleyRedirectUri") or DEFAULT_REDIRECT_URI,
        "expiresAt": token.get("expiresAt"),
    }


def build_authorization_url() -> dict[str, str]:
    with connect() as conn:
        integrations = load_settings_with_secrets(conn, "integrations", {})
        client_id = integrations.get("mendeleyClientId")
        redirect_uri = integrations.get("mendeleyRedirectUri") or DEFAULT_REDIRECT_URI
        if not client_id:
            raise ValueError("请先在设置中填写 Mendeley OAuth Client ID。")
        state = secrets.token_urlsafe(24)
        upsert_setting(
            conn,
            "mendeley_oauth_pending",
            {"state": state, "redirectUri": redirect_uri, "createdAt": _now_iso()},
        )
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "all",
            "state": state,
        }
    )
    return {"authorizationUrl": f"{AUTH_URL}?{query}", "redirectUri": redirect_uri}


async def handle_callback(code: str | None, state: str | None, error: str | None = None) -> HTMLResponse:
    if error:
        return _callback_page("Mendeley 授权失败", f"Mendeley 返回错误：{error}")
    if not code or not state:
        return _callback_page("Mendeley 授权失败", "回调缺少 code 或 state。")

    with connect() as conn:
        integrations = load_settings_with_secrets(conn, "integrations", {})
        pending = get_setting(conn, "mendeley_oauth_pending", {})
        client_id = integrations.get("mendeleyClientId")
        client_secret = integrations.get("mendeleyClientSecret")
        redirect_uri = pending.get("redirectUri") or integrations.get("mendeleyRedirectUri") or DEFAULT_REDIRECT_URI
        expected_state = pending.get("state")

    if not expected_state or not secrets.compare_digest(str(expected_state), state):
        return _callback_page("Mendeley 授权失败", "授权 state 校验失败。请回到艾瑞德设置页重新点击“OAuth 连接”生成新的授权链接，再试一次。")
    if not client_id or not client_secret:
        return _callback_page("Mendeley 授权失败", "缺少 Mendeley Client ID 或 Client Secret。请先回到艾瑞德设置页填写并保存这两项，再重新发起授权。")

    try:
        token = await _exchange_code(client_id, client_secret, code, redirect_uri)
    except Exception as exc:
        return _callback_page(
            "Mendeley 授权失败",
            f"换取 token 失败：{exc}。常见原因：Client ID / Secret 不匹配、应用未审核，或回调地址与开发者后台配置不一致。请核对后重新发起授权。",
        )

    with connect() as conn:
        record: dict[str, Any] = {
            "tokenType": token.get("tokenType") or "bearer",
            "expiresAt": token.get("expiresAt"),
        }
        if token.get("accessToken"):
            if not set_secret("mendeleyAccessToken", token["accessToken"]):
                record["accessToken"] = token["accessToken"]
        if token.get("refreshToken"):
            if not set_secret("mendeleyRefreshToken", token["refreshToken"]):
                record["refreshToken"] = token["refreshToken"]
        upsert_setting(conn, "mendeley_oauth", record)
        conn.execute("DELETE FROM settings WHERE key = 'mendeley_oauth_pending'")

    return _callback_page("Mendeley 已连接", "授权已保存。现在可以回到艾瑞德，设置页会自动显示“已连接”，之后即可同步官方库。")


def disconnect() -> dict[str, bool]:
    with connect() as conn:
        conn.execute("DELETE FROM settings WHERE key IN ('mendeley_oauth', 'mendeley_oauth_pending')")
    delete_secret("mendeleyAccessToken")
    delete_secret("mendeleyRefreshToken")
    return {"connected": False}


def resolve_system_http_proxy() -> str | None:
    """Return OS-level HTTP(S) proxy URL when env proxy variables are unset."""
    if any(os.environ.get(name) for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")):
        return None
    try:
        proxies = urllib.request.getproxies()
    except Exception:
        return None
    for scheme in ("https", "http"):
        candidate = proxies.get(scheme)
        if candidate and candidate.startswith(("http://", "https://")):
            return candidate
    return None


def build_mendeley_async_client(timeout: httpx.Timeout | float, *, follow_redirects: bool = False) -> httpx.AsyncClient:
    """Create an AsyncClient configured for Mendeley/CDN requests with proxy support."""
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": follow_redirects,
        "trust_env": True,
    }
    system_proxy = resolve_system_http_proxy()
    if system_proxy:
        kwargs["proxy"] = system_proxy
    return httpx.AsyncClient(**kwargs)


async def _exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str) -> dict[str, Any]:
    async with build_mendeley_async_client(20) as client:
        response = await client.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            },
            auth=(client_id, client_secret),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        response.raise_for_status()
        payload = response.json()
    expires_in = int(payload.get("expires_in") or 3600)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    return {
        "accessToken": payload.get("access_token"),
        "refreshToken": payload.get("refresh_token"),
        "tokenType": payload.get("token_type") or "bearer",
        "expiresAt": expires_at.isoformat(),
    }


def _callback_page(title: str, detail: str) -> HTMLResponse:
    html = f"""
    <!doctype html>
    <html lang="zh-CN">
      <head>
        <meta charset="utf-8" />
        <title>{title}</title>
        <style>
          body {{
            margin: 0;
            font-family: "Segoe UI", system-ui, sans-serif;
            background: #f5f6f8;
            color: #17201a;
            display: grid;
            min-height: 100vh;
            place-items: center;
          }}
          main {{
            width: min(560px, calc(100vw - 40px));
            background: #fff;
            border: 1px solid #dfe4df;
            border-radius: 8px;
            padding: 28px;
            box-shadow: 0 20px 60px rgba(16, 24, 40, 0.14);
          }}
          h1 {{ margin: 0 0 10px; font-size: 22px; }}
          p {{ margin: 0; line-height: 1.6; color: #4f5d51; }}
        </style>
      </head>
      <body>
        <main>
          <h1>{title}</h1>
          <p>{detail}</p>
        </main>
      </body>
    </html>
    """
    return HTMLResponse(html)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
