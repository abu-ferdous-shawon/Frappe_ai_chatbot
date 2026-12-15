
function manage_policy_documents(frm) {
	const controller = "frappe_ai_assistant.frappe_ai_assistant.doctype.ai_assistant_settings.ai_assistant_settings";
	const dialog = new frappe.ui.Dialog({
		title: __("HR Policy Documents"),
		fields: [{ fieldname: "documents", fieldtype: "HTML" }],
		primary_action_label: __("Upload policy"),
		primary_action() {
			new frappe.ui.FileUploader({
				method: `${controller}.upload_policy_document`,
				doctype: frm.doctype,
				docname: frm.doc.name,
				dialog_title: __("Upload HR policy"),
				restrictions: { allowed_file_types: [".pdf", ".docx", ".txt", ".md"] },
				disable_file_browser: true,
				allow_web_link: false,
				allow_take_photo: false,
				allow_google_drive: false,
				allow_toggle_private: false,
				allow_toggle_optimize: false,
				on_success() {
					frappe.show_alert({ message: __("Policy uploaded"), indicator: "green" });
					refresh_documents();
				},
			});
		},
	});
	const wrapper = dialog.get_field("documents").$wrapper;
	const refresh_documents = () => frappe.call({
		method: `${controller}.list_policy_documents`,
		type: "GET",
		callback({ message: documents }) {
			wrapper.empty();
			if (!documents.length) {
				wrapper.text(__("No policy documents have been uploaded."));
				return;
			}
			for (const filename of documents) {
				const row = $("<div>").addClass("d-flex align-items-center justify-content-between py-2 border-bottom");
				$("<span>").addClass("text-break mr-3").text(filename).appendTo(row);
				$("<button>", { type: "button", class: "btn btn-default btn-xs" }).text(__("Remove"))
					.on("click", () => {
						const safe_name = frappe.utils.escape_html(filename);
						frappe.confirm(__("Remove {0} from the policy library?", [safe_name]), () => {
							frappe.call({
								method: `${controller}.remove_policy_document`,
								args: { filename },
								freeze: true,
								callback: refresh_documents,
							});
						});
					}).appendTo(row);
				row.appendTo(wrapper);
			}
		},
	});
	wrapper.text(__("Loading policy documents…"));
	dialog.show();
	refresh_documents();
}

frappe.ui.form.on("AI Assistant Settings", {
	refresh(frm) {
		frm.add_custom_button(__("HR Policy Documents"), () => manage_policy_documents(frm));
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
