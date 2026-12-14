app_name = "frappe_ai_assistant"
app_title = "Frappe AI Assistant"
app_publisher = "Starkology"
app_description = "Permission-aware AI chat assistant for Frappe, ERPNext and HRMS"
app_email = "shawon@gmail.com"
app_license = "MIT"

required_apps = ["frappe"]

# One small loader; it pulls in the widget from this app's own assets.
app_include_js = ["/assets/frappe_ai_assistant/js/ai_assistant_loader.js"]

after_install = "frappe_ai_assistant.install.after_install"

scheduler_events = {
    "daily": ["frappe_ai_assistant.tasks.daily"],
    "weekly": ["frappe_ai_assistant.tasks.weekly"],
}
