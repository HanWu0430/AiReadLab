from __future__ import annotations

"""Local secret storage for the Paper Read Agent backend.

Secrets (API keys, Mendeley OAuth credentials) are stored ONLY in the local
SQLite database under the `secrets` settings record. The application
deliberately does not touch the operating system keychain/credential store:
earlier keychain usage could block the whole backend behind an unanswered
macOS authorization prompt, and the product decision is to keep every piece
of app data inside the local data directory.
"""

from typing import Any

from .database import connect, get_setting, upsert_setting

SECRETS_SETTING_KEY = "secrets"

# (settings record key, field name inside that record, storage entry name)
SECRET_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("llm", "apiKey", "apiKey"),
    ("embedding", "embeddingApiKey", "embeddingApiKey"),
    ("embedding", "rerankerApiKey", "rerankerApiKey"),
    ("integrations", "mendeleyClientSecret", "mendeleyClientSecret"),
    ("mendeley_oauth", "accessToken", "mendeleyAccessToken"),
    ("mendeley_oauth", "refreshToken", "mendeleyRefreshToken"),
)

_SECRET_FIELD_LOOKUP = {(record_key, field): entry for record_key, field, entry in SECRET_FIELDS}


def secrets_backend_label() -> str:
    return "database"


def _read_store(conn: Any | None = None) -> dict[str, Any]:
    if conn is not None:
        value = get_setting(conn, SECRETS_SETTING_KEY, {})
    else:
        with connect() as own:
            value = get_setting(own, SECRETS_SETTING_KEY, {})
    return value if isinstance(value, dict) else {}


def _write_store(store: dict[str, Any], conn: Any | None = None) -> None:
    if conn is not None:
        upsert_setting(conn, SECRETS_SETTING_KEY, store)
    else:
        with connect() as own:
            upsert_setting(own, SECRETS_SETTING_KEY, store)


def get_secret(name: str) -> str:
    value = get_secret_ok(name)
    return value or ""


def get_secret_ok(name: str, conn: Any | None = None) -> str | None:
    """Read a secret; returns None when it has never been stored."""
    value = _read_store(conn).get(name)
    if value is None:
        return None
    return str(value) or ""


def set_secret(name: str, value: str, conn: Any | None = None) -> bool:
    """Store a secret in the local database. Returns True on success."""
    store = _read_store(conn)
    if not value:
        store.pop(name, None)
    else:
        store[name] = value
    _write_store(store, conn)
    return True


def delete_secret(name: str, conn: Any | None = None) -> bool:
    store = _read_store(conn)
    if name in store:
        store.pop(name, None)
        _write_store(store, conn)
    return True


def load_settings_with_secrets(conn: Any, settings_key: str, fallback: dict[str, Any]) -> dict[str, Any]:
    """Read a settings record with its secret fields injected from local storage.

    Legacy plaintext values that are still embedded in the record (older
    schemas) are lazily moved into the `secrets` store and erased from the
    record, so secrets live in exactly one place.
    """
    record = dict(fallback)
    record.update(get_setting(conn, settings_key, {}) or {})
    store = _read_store(conn)
    changed = False
    for record_key, field, entry_name in SECRET_FIELDS:
        if record_key != settings_key:
            continue
        inline = record.get(field)
        if inline and not store.get(entry_name):
            store[entry_name] = str(inline)
            record[field] = ""
            changed = True
        record[field] = str(store.get(entry_name) or "")
    if changed:
        scrubbed = {key: value for key, value in record.items() if (settings_key, key) not in _SECRET_FIELD_LOOKUP}
        upsert_setting(conn, settings_key, scrubbed)
        _write_store(store, conn)
    return record


def migrate_all_secrets(conn: Any) -> None:
    for settings_key in {record_key for record_key, _, _ in SECRET_FIELDS}:
        load_settings_with_secrets(conn, settings_key, {})


def split_secret_fields(settings_key: str, record: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Split a merged settings record into (public record, secret updates)."""
    public = dict(record)
    secret_updates: dict[str, str] = {}
    for record_key, field, _entry_name in SECRET_FIELDS:
        if record_key != settings_key:
            continue
        value = record.get(field)
        public.pop(field, None)
        if value:
            secret_updates[field] = str(value)
    return public, secret_updates


def persist_secret_fields(
    conn: Any,
    settings_key: str,
    record: dict[str, Any],
) -> dict[str, Any]:
    """Persist a settings record, routing secret fields to the secrets store.

    Returns the public record that was written to SQLite.
    """
    public, secret_updates = split_secret_fields(settings_key, record)
    if secret_updates:
        store = _read_store(conn)
        for field, value in secret_updates.items():
            store[_SECRET_FIELD_LOOKUP[(settings_key, field)]] = value
        _write_store(store, conn)
    upsert_setting(conn, settings_key, public)
    return public
