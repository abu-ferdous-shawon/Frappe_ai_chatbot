"""One Frappe site = the site this worker is serving. No sites file, no hosts map."""
import re
from contextlib import contextmanager
from dataclasses import dataclass, field

from pydantic import SecretStr

from frappe_ai_assistant.engine.config import settings

PACK_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class SiteConfigError(Exception):
    pass


def _split(text) -> list[str]:
    return [part.strip() for part in str(text or "").replace("\n", ",").split(",") if part.strip()]


@dataclass(frozen=True)
class SiteConfig:
    name: str
    llm_provider: str = "gemini"
    llm_model: str = ""
    gemini_api_key: SecretStr = field(default=SecretStr(""), repr=False)
    groq_api_key: SecretStr = field(default=SecretStr(""), repr=False)
    groq_fallback_model: str = ""
    embedding_provider: str = "gemini"
    embedding_model: str = "gemini-embedding-001"
    knowledge_packs: tuple[str, ...] = ()
    indexing_schedule: str = "manual"
    index_include_doctypes: tuple[str, ...] = ()
    index_exclude_doctypes: tuple[str, ...] = ()
    write_doctypes: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()
    frappe_url: str = ""
    # Kept so old call sites that fingerprint the credentials keep working.
    api_key: SecretStr = field(default=SecretStr(""), repr=False)
    api_secret: SecretStr = field(default=SecretStr(""), repr=False)


def _site_name() -> str:
    try:
        import frappe
        return frappe.local.site or "default"
    except Exception:
        return "default"


def current_site() -> SiteConfig:
    """Built from the Settings DocType on each call (the doc itself is cached by Frappe)."""
    return SiteConfig(
        name=_site_name(),
        llm_provider=settings.llm_provider,
        llm_model=settings.llm_model or settings.gemini_model,
        gemini_api_key=settings.gemini_api_key,
        groq_api_key=settings.groq_api_key,
        groq_fallback_model=settings.groq_fallback_model,
        embedding_provider=settings.embedding_provider,
        embedding_model=settings.embedding_model,
        knowledge_packs=tuple(_split(settings.knowledge_packs)),
        indexing_schedule=settings.indexing_schedule,
        index_include_doctypes=tuple(_split(settings.index_include_doctypes)),
        index_exclude_doctypes=tuple(_split(settings.index_exclude_doctypes)),
        write_doctypes=tuple(_split(settings.write_doctypes)),
        frappe_url=_site_name(),
    )


def get_default_site() -> SiteConfig:
    return current_site()


def get_sites() -> dict[str, SiteConfig]:
    site = current_site()
    return {site.name: site}


def site_for_host(host: str | None) -> SiteConfig:
    return current_site()


def clear_site_cache() -> None:
    pass


@contextmanager
def use_site(name: str):
    yield
