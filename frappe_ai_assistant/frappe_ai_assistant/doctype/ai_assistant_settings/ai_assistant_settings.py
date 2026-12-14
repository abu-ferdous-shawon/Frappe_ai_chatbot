import frappe
from frappe.model.document import Document


class AIAssistantSettings(Document):
    def validate(self):
        if self.llm_provider == "gemini" and self.enabled and not self.get_password("gemini_api_key", raise_exception=False):
            frappe.msgprint("Add a Gemini API key so the assistant can answer.", indicator="orange", alert=True)

    def on_update(self):
        from frappe_ai_assistant.runtime import clear_runtime_caches
        clear_runtime_caches()
