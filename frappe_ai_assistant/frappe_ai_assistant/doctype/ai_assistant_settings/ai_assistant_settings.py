import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.file_manager import check_max_file_size

from frappe_ai_assistant.engine.core.policy_index import SUPPORTED, read_text
from frappe_ai_assistant.engine.tools.hr.policy import policy_folders


class AIAssistantSettings(Document):
    def validate(self):
        if self.llm_provider == "gemini" and self.enabled and not self.get_password("gemini_api_key", raise_exception=False):
            frappe.msgprint("Add a Gemini API key so the assistant can answer.", indicator="orange", alert=True)

    def on_update(self):
        from frappe_ai_assistant.runtime import clear_runtime_caches
        clear_runtime_caches()


def _policy_filename(filename: str | None) -> bool:
    return bool(filename and len(filename.encode()) <= 255
                and not filename.startswith((".", "~$")) and not any(c in filename for c in "/\\")
                and all(c.isprintable() for c in filename) and Path(filename).suffix.lower() in SUPPORTED)


def _policy_documents(folders: tuple[Path, ...]) -> dict[str, Path]:
    documents = {}
    for folder in folders:
        for path in folder.glob("*"):
            if _policy_filename(path.name) and not path.is_symlink() and path.is_file():
                documents.setdefault(path.name, path)
    return documents


@frappe.whitelist(methods=["GET"])
def list_policy_documents() -> list[str]:
    frappe.only_for("System Manager")
    return sorted(_policy_documents(policy_folders()), key=str.casefold)


@frappe.whitelist(methods=["POST"])
def upload_policy_document() -> str:
    frappe.only_for("System Manager")
    filename = getattr(frappe.local, "uploaded_filename", None)
    content = getattr(frappe.local, "uploaded_file", None)
    if not _policy_filename(filename) or not content:
        frappe.throw(_("Choose a PDF, DOCX, TXT, or Markdown policy document to upload."))
    check_max_file_size(content)
    folders = policy_folders()
    if filename in _policy_documents(folders):
        frappe.throw(_("A policy document with this name already exists. Remove it or choose a different filename."))
    folder = folders[0]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, prefix=".upload-", suffix=Path(filename).suffix) as pending:
        pending.write(content)
        pending.flush()
        try:
            text = read_text(Path(pending.name))
        except Exception:
            frappe.throw(_("The selected policy document could not be read."))
        if not text.strip():
            frappe.throw(_("This document has no searchable text. For a scanned PDF, add a text layer and try again."))
        try:
            os.link(pending.name, folder / filename)
        except FileExistsError:
            frappe.throw(_("A policy document with this name already exists. Remove it or choose a different filename."))
    return filename


@frappe.whitelist(methods=["POST"])
def remove_policy_document(filename: str):
    frappe.only_for("System Manager")
    path = _policy_documents(policy_folders()).get(filename)
    if path is not None:
        path.unlink(missing_ok=True)
