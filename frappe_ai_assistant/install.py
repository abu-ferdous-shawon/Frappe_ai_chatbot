import frappe


def after_install():
    """Create the folders for site-local data and give a first hint in the log."""
    for part in ("policies", "indexes", "reports"):
        frappe.create_folder(frappe.get_site_path("private", "ai_assistant", part))
    frappe.logger("ai_assistant", allow_site=True).info(
        "AI Assistant installed. Open 'AI Assistant Settings' to add an API key and build the index.")
