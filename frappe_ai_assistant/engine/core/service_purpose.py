"""Compatibility import for app.frappe_client.service_purpose."""
import sys

from frappe_ai_assistant.engine.frappe_client import service_purpose

sys.modules[__name__] = service_purpose
