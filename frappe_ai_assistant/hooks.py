from hashlib import sha256 as _sha256
from pathlib import Path as _Path

app_name = "frappe_ai_assistant"
app_title = "Frappe AI Assistant"
app_publisher = "Starkology"
app_description = "Permission-aware AI chat assistant for Frappe, ERPNext and HRMS"
app_email = "shawon@gmail.com"
app_license = "MIT"

required_apps = ["frappe"]

# Include the widget's content version in the unbundled Desk asset URL.
def _widget_version():
    js = _Path(__file__).parent / "public" / "js"
    digest = _sha256()
    for path in (js / "ai_assistant_loader.js", js / "ai_assistant" / "ai_chat.js",
                 js / "ai_assistant" / "chat_message.js"):
        digest.update(_sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]


app_include_js = [f"/assets/frappe_ai_assistant/js/ai_assistant_loader.js?v={_widget_version()}"]

after_install = "frappe_ai_assistant.install.after_install"

scheduler_events = {
    "daily": ["frappe_ai_assistant.tasks.daily"],
    "weekly": ["frappe_ai_assistant.tasks.weekly"],
}
