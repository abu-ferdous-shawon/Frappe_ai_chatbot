frappe.ui.form.on("AI Assistant Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Build / refresh index"), () => {
			frappe.call({
				method: "frappe_ai_assistant.api.sync_index",
				args: { force: 0 },
				freeze: true,
				freeze_message: __("Queueing index build..."),
				callback: (r) => frappe.show_alert({ message: r.message, indicator: "green" }),
			});
		}, __("Index"));
		frm.add_custom_button(__("Force full rebuild"), () => {
			frappe.confirm(__("Rebuild every DocType and report from scratch?"), () => {
				frappe.call({
					method: "frappe_ai_assistant.api.sync_index",
					args: { force: 1 },
					callback: (r) => frappe.show_alert({ message: r.message, indicator: "green" }),
				});
			});
		}, __("Index"));
		frappe.call({
			method: "frappe_ai_assistant.api.index_status",
			callback: (r) => frm.get_field("index_status").$wrapper.html(frappe.utils.escape_html(r.message || "")),
		});
	},
});
