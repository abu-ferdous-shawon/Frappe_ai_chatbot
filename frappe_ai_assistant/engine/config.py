"""Settings for the engine, read from the "AI Assistant Settings" single DocType.

The attribute names match the old environment-based settings, so the engine code
did not have to change. Secrets come from Password fields (encrypted by Frappe).
"""
from pydantic import SecretStr

_DEFAULTS: dict = {
    "llm_provider": "gemini", "llm_model": "", "gemini_model": "gemini-3.5-flash-lite",
    "groq_fallback_model": "",
    "embedding_provider": "gemini", "embedding_model": "gemini-embedding-001",
    "knowledge_packs": "erpnext_core,hrms_core", "knowledge_pack_dir": "",
    "index_include_doctypes": "", "index_exclude_doctypes": "", "write_doctypes": "",
    "indexing_schedule": "manual", "registry_profile": "frappe_hrms_v16",
    "policy_language": "English", "policy_dir": "policies",
    "role_cache_seconds": 0, "hr_admin_employees": "",
    "rate_limit_chat_per_minute": 20, "max_request_bytes": 20_000_000,
    "speech_enabled": False, "speech_model": "", "speech_output_style": "Auto", "speech_rate_per_minute": 10,
    "frappe_auth_mode": "user_session", "dev_mode": False,
    "environment": "production", "log_level": "INFO", "log_json": True, "log_file": "",
    "log_max_mb": 10, "log_backups": 5, "audit_log_file": "", "audit_log_max_mb": 10,
    "audit_log_backups": 10, "metadata_index_dir": "", "sites_file": "",
    "enabled": 1, "enable_writes": 1, "enable_hr_tools": 1,
}
_SECRETS = ("gemini_api_key", "groq_api_key")
_DOCTYPE = "AI Assistant Settings"


def _document():
    try:
        import frappe
        return frappe.get_cached_doc(_DOCTYPE)
    except Exception:       # frappe not initialised (tests, import time) or doctype not migrated yet
        return None


def _site_dir(*parts: str) -> str:
    try:
        import frappe
        return frappe.get_site_path("private", "ai_assistant", *parts)
    except Exception:
        return ""


_SITE_PATHS = {"metadata_index_dir": ("indexes",), "policy_dir": ("policies",)}


class _Settings:
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        if name in _SITE_PATHS:
            return _site_dir(*_SITE_PATHS[name]) or _DEFAULTS[name] or name
        if name not in _DEFAULTS and name not in _SECRETS:
            raise AttributeError(f"unknown setting {name!r}")
        doc = _document()
        if name in _SECRETS:
            value = ""
            if doc is not None:
                try:
                    value = doc.get_password(name, raise_exception=False) or ""
                except Exception:
                    value = ""
            return SecretStr(value)
        value = doc.get(name) if doc is not None else None
        default = _DEFAULTS[name]
        if value in (None, ""):
            return default
        return type(default)(value) if isinstance(default, (int, bool)) else value

    def __repr__(self) -> str:
        return "<AI Assistant Settings>"


settings = _Settings()
