"""Background jobs: building the metadata search index."""
import frappe


def sync_metadata_index(force: bool = False) -> dict:
    """Read DocType and report metadata (never record data) and rebuild the search index.

    Runs as Administrator because it must see the whole catalog. It only uses the structural
    "indexing" purpose of the service client; user questions never run with these rights.
    """
    from frappe_ai_assistant import runtime
    from frappe_ai_assistant.engine.core.sites import current_site
    from frappe_ai_assistant.engine.indexer.sync import sync_metadata

    previous = frappe.session.user
    frappe.set_user("Administrator")
    try:
        runtime.ensure_ready()
        result = sync_metadata(current_site(), force=bool(force))
        frappe.logger("ai_assistant", allow_site=True).info("index sync: %s", result.get("state"))
        return result
    finally:
        frappe.set_user(previous)


def _scheduled(frequency: str) -> None:
    settings = frappe.get_cached_doc("AI Assistant Settings")
    if settings.enabled and (settings.indexing_schedule or "").lower() == frequency:
        sync_metadata_index()


def daily() -> None:
    _scheduled("daily")


def weekly() -> None:
    _scheduled("weekly")
