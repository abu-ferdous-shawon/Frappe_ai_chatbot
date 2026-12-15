"""Frappe access for the engine, running inside the Frappe process.

Every call runs as frappe.session.user through Frappe's own permission-checked
APIs (get_list, get_doc, has_permission, delete_doc ...), so Role Permissions,
User Permissions, permlevel and workflows apply natively. Nothing is sent over HTTP.
The "service" client (ignore_permissions) exists only for the structural lookups
declared in service_purpose.py, exactly as before.
"""
import json
import logging
import re
from typing import Any
from urllib.parse import unquote, urlparse

from frappe_ai_assistant.engine.auth.credentials import current_holder
from frappe_ai_assistant.engine.core.media import sniff_image
from frappe_ai_assistant.engine.frappe_client.service_purpose import active_purpose
from frappe_ai_assistant.engine.knowledge_packs.redactor import NeverSendPolicy, current_policy

log = logging.getLogger("hr_ai.service")

MAX_LIMIT = 200
MAX_FILE_BYTES = 5 * 1024 * 1024
FIELD_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
ORDER_FIELD = re.compile(r"([A-Za-z_][A-Za-z_0-9]*)(?:\s+(?:asc|desc))?", re.IGNORECASE)
VALIDATION_ERRORS = frozenset({"ValidationError", "MandatoryError", "DataError", "InvalidFilterOperator",
                               "InvalidFieldNameError", "InvalidDateError"})
DATABASE_ERRORS = frozenset({"ProgrammingError", "OperationalError", "UndefinedColumn"})
STANDARD_COLUMNS = ("name", "owner", "creation", "modified", "modified_by", "docstatus", "idx")
DISPLAY_FIELD_TYPES = frozenset({
    "Section Break", "Column Break", "Tab Break", "HTML", "Fold", "Heading",
    "Button", "Image", "Attachment Gallery", "Vue Component",
})
NON_COLUMN_TYPES = DISPLAY_FIELD_TYPES | {"Table", "Table MultiSelect", "Password"}

_STATUS = {"PermissionError": 403, "DoesNotExistError": 404, "TimestampMismatchError": 409,
           "ValidationError": 417, "MandatoryError": 417, "LinkValidationError": 417,
           "DuplicateEntryError": 409, "CSRFTokenError": 403}


class FrappeError(Exception):
    """Same shape the engine always used: HTTP-like status plus Frappe's exception name."""

    def __init__(self, status_code: int, message: str, *, error_type: str = "",
                 error_message: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.error_type = error_type
        self.error_message = error_message


class UserLoginRequired(FrappeError):
    def __init__(self):
        super().__init__(401, "this request needs the user's own Frappe login")


class ServicePurposeRequired(FrappeError):
    def __init__(self):
        super().__init__(500, "the service account was used without a declared purpose")


_strict_user_login = False


def enforce_user_login(on: bool = True) -> None:
    global _strict_user_login
    _strict_user_login = on


def _frappe():
    import frappe
    return frappe


def _jsonable(value):
    frappe = _frappe()
    return json.loads(frappe.as_json(value))


def _translate(exc: Exception) -> FrappeError:
    if isinstance(exc, FrappeError):
        return exc
    kind = type(exc).__name__
    if kind not in _STATUS and kind not in VALIDATION_ERRORS:
        log.exception("Frappe call failed (%s)", kind)
    status = _STATUS.get(kind)
    if status is None:
        status = 417 if kind in VALIDATION_ERRORS else 500
    validation_detail = str(exc) if kind in VALIDATION_ERRORS | DATABASE_ERRORS else ""
    return FrappeError(status, "Frappe request failed", error_type=kind, error_message=validation_detail)


class FrappeClient:
    """Permission-checked access as the signed-in user (or a structural lookup when ignore_permissions)."""

    def __init__(self, *, ignore_permissions: bool = False):
        self.ignore_permissions = ignore_permissions
        self.acts_as_user = not ignore_permissions
        self.base_url = ""

    # ---------- field and filter checks (unchanged policy rules) ----------

    def _list_fields(self, doctype: str, fields: list[str] | None, policy: NeverSendPolicy) -> list[str]:
        requested = list(fields or ["name"])
        if "*" in requested:
            meta = next((doc for doc in self.get_meta(doctype) if doc.get("name") == doctype), None)
            if meta is None:
                raise FrappeError(403, "could not resolve a safe field list")
            requested = [field for field in requested if field != "*"] + list(STANDARD_COLUMNS)
            requested.extend(
                row["fieldname"] for row in meta.get("fields", [])
                if row.get("fieldname") and row.get("fieldtype") not in NON_COLUMN_TYPES
                and row.get("is_virtual") not in (True, 1, "1")
            )
        if any(not isinstance(field, str) or not FIELD_NAME.fullmatch(field) for field in requested):
            raise FrappeError(400, "fields must be simple field names")
        projected = policy.project(list(dict.fromkeys(requested)), doctype)
        if not projected:
            raise FrappeError(403, "no requested fields are available")
        return projected

    @staticmethod
    def _check_query_fields(policy, doctype, filters, order_by) -> None:
        if isinstance(filters, dict):
            columns = [(doctype, name) for name in filters]
        else:
            columns = [(part[0], part[1]) if len(part) == 4 else (doctype, part[0])
                       for part in (filters or []) if isinstance(part, (list, tuple)) and len(part) in (3, 4)]
        if order_by:
            for term in order_by.split(","):
                match = ORDER_FIELD.fullmatch(term.strip())
                if not match:
                    raise FrappeError(400, "order_by must contain simple field names")
                columns.append((doctype, match[1]))
        for source, name in columns:
            if not isinstance(source, str) or not isinstance(name, str) or not FIELD_NAME.fullmatch(name):
                raise FrappeError(400, "filters must use simple field names")
            if policy.blocked(name, source):
                raise FrappeError(403, "a requested filter or sort field is unavailable")

    # ---------- reads ----------

    def get_list(self, doctype: str, fields: list[str] | None = None,
                 filters: dict | list | None = None, order_by: str | None = None,
                 limit: int = 20, start: int = 0, *,
                 or_filters: dict | list | None = None) -> list[dict[str, Any]]:
        policy = current_policy()
        self._check_query_fields(policy, doctype, filters, order_by)
        self._check_query_fields(policy, doctype, or_filters, None)
        projection = self._list_fields(doctype, fields, policy)
        kwargs: dict[str, Any] = {
            "fields": projection, "filters": filters or None, "or_filters": or_filters or None,
            "limit_page_length": min(limit, MAX_LIMIT), "limit_start": max(start, 0),
            "ignore_permissions": self.ignore_permissions,
        }
        if order_by:
            kwargs["order_by"] = order_by
        try:
            rows = _frappe().get_list(doctype, **kwargs)
        except Exception as exc:
            raise _translate(exc) from None
        return policy.sanitize(_jsonable(rows), doctype)

    def get_all(self, doctype: str, fields: list[str] | None = None,
                filters: dict | list | None = None, order_by: str | None = None,
                max_rows: int = 2000, *, or_filters: list | None = None) -> list[dict[str, Any]]:
        if fields and "*" in fields:
            fields = self._list_fields(doctype, fields, current_policy())
        rows: list[dict[str, Any]] = []
        options = {"or_filters": or_filters} if or_filters else {}
        while len(rows) < max_rows:
            page = self.get_list(doctype, fields, filters, order_by,
                                 limit=MAX_LIMIT, start=len(rows), **options)
            rows.extend(page)
            if len(page) < MAX_LIMIT:
                break
        return rows[:max_rows]

    def get_doc(self, doctype: str, name: str, fields: list[str] | None = None) -> dict[str, Any]:
        policy = current_policy()
        include = set(policy.project(fields, doctype)) if fields is not None else None
        if include is not None and not include:
            return {}
        frappe = _frappe()
        try:
            doc = frappe.get_doc(doctype, name)
            if not self.ignore_permissions:
                doc.check_permission("read")
                doc.apply_fieldlevel_read_permissions()
            data = _jsonable(doc.as_dict())
        except Exception as exc:
            raise _translate(exc) from None
        if include is not None:
            data = {field: value for field, value in data.items() if field in include}
        return policy.sanitize(data, doctype, document=True)

    def get_aggregate(self, doctype: str, function: str, aggregate_field: str, *,
                      group_by: str | None = None, filters: list | None = None,
                      limit: int = 51) -> list[dict]:
        if function not in {"count", "sum", "avg", "min", "max"}:
            raise FrappeError(400, "unsupported aggregation")
        policy = current_policy()
        columns = [aggregate_field] + ([group_by] if group_by else [])
        if any(not FIELD_NAME.fullmatch(column) for column in columns):
            raise FrappeError(400, "aggregation fields must be simple field names")
        if policy.project(columns, doctype) != columns:
            raise FrappeError(403, "an aggregation field is unavailable")
        self._check_query_fields(policy, doctype, filters, group_by)
        fields = ([group_by] if group_by else []) + [{function.upper(): aggregate_field, "as": "_metric"}]
        kwargs: dict[str, Any] = {"fields": fields, "filters": filters or None,
                                  "limit_page_length": min(limit, MAX_LIMIT),
                                  "ignore_permissions": self.ignore_permissions}
        if group_by:
            kwargs.update(group_by=group_by, order_by=f"{group_by} asc")
        try:
            rows = _frappe().get_list(doctype, **kwargs)
        except Exception as exc:
            raise _translate(exc) from None
        return policy.sanitize(_jsonable(rows), doctype)

    def call_method(self, method_path: str, params: dict | None = None) -> Any:
        """Call a whitelisted Frappe function as the signed-in user (same rules as /api/method)."""
        policy = current_policy()
        frappe = _frappe()
        try:
            method = frappe.get_attr(method_path)
        except Exception:
            raise FrappeError(404, "method not found") from None
        try:
            if not self.ignore_permissions:
                frappe.is_whitelisted(method)
            value = frappe.call(method, **(params or {}))
            value = _jsonable(value)
        except Exception as exc:
            raise _translate(exc) from None
        if method_path == "frappe.desk.query_report.run":
            return policy.sanitize_report(value)
        return policy.sanitize(value)

    def search_link(self, doctype: str, text: str, *, reference_doctype: str, fieldname: str,
                    filters: dict | None = None, start: int = 0, limit: int = 20) -> list[dict[str, str]]:
        if not self.acts_as_user:
            raise UserLoginRequired()
        policy = current_policy()
        if policy.blocked("name", doctype):
            raise FrappeError(403, "linked record IDs are unavailable")
        self._check_query_fields(policy, doctype, filters, None)
        params = {
            "doctype": doctype, "txt": text, "page_length": limit,
            "reference_doctype": reference_doctype, "link_fieldname": fieldname,
        }
        if filters:
            params["filters"] = json.dumps(filters)
        if start:
            params["start"] = start
        rows = self.call_method("frappe.desk.search.search_link", params)
        if not isinstance(rows, list):
            return []
        return [{"value": row["value"], "label": row["value"]} for row in rows[:limit]
                if isinstance(row, dict) and isinstance(row.get("value"), str) and row["value"]]

    def has_document_permission(self, doctype: str, permission: str, name: str | None = None) -> bool:
        if self.ignore_permissions:
            return True
        try:
            return bool(_frappe().has_permission(doctype, ptype=permission, doc=name or None))
        except Exception as exc:
            raise _translate(exc) from None

    # ---------- writes (Frappe checks create/write/delete permission itself) ----------

    def _require_user(self) -> None:
        if not self.acts_as_user:
            raise UserLoginRequired()

    def create_document(self, doctype: str, payload: dict) -> dict:
        self._require_user()
        frappe = _frappe()
        try:
            doc = frappe.get_doc({**payload, "doctype": doctype}).insert()
            return current_policy().sanitize(_jsonable(doc.as_dict()), doctype, document=True)
        except Exception as exc:
            raise _translate(exc) from None

    def update_document(self, doctype: str, name: str, payload: dict, *, modified: str) -> dict:
        self._require_user()
        if name in {"", ".", ".."} or "/" in name or "\\" in name:
            raise FrappeError(400, "invalid record ID")
        frappe = _frappe()
        try:
            doc = frappe.get_doc(doctype, name)
            doc.update({**payload, "modified": modified})
            doc.save()
            return current_policy().sanitize(_jsonable(doc.as_dict()), doctype, document=True)
        except Exception as exc:
            raise _translate(exc) from None

    def delete_document(self, doctype: str, name: str) -> None:
        self._require_user()
        if name in {"", ".", ".."} or "/" in name or "\\" in name:
            raise FrappeError(400, "invalid record ID")
        try:
            _frappe().delete_doc(doctype, name)
        except Exception as exc:
            raise _translate(exc) from None

    # ---------- metadata and files ----------

    def get_meta(self, doctype: str) -> list[dict[str, Any]]:
        """Field list for a doctype and its child tables, from Frappe's own meta."""
        frappe = _frappe()
        try:
            if not self.ignore_permissions and not frappe.has_permission(doctype, "read"):
                raise frappe.PermissionError(doctype)
            meta = frappe.get_meta(doctype)
            metas = [meta]
            for row in meta.get_table_fields():
                if row.options and all(m.name != row.options for m in metas):
                    metas.append(frappe.get_meta(row.options))
            return [d for d in _jsonable([m.as_dict() for m in metas]) if isinstance(d, dict)]
        except Exception as exc:
            raise _translate(exc) from None

    @staticmethod
    def _safe_file_path(file_url: str) -> str:
        parsed = urlparse(str(file_url).strip())
        if parsed.scheme or parsed.netloc:
            raise FrappeError(0, "external file addresses are not allowed")
        path = unquote(parsed.path)
        if (not path.startswith(("/files/", "/private/files/"))
                or ".." in path.split("/") or "\\" in path):
            raise FrappeError(0, "file path is not allowed")
        return path

    def get_file(self, file_url: str) -> tuple[bytes, str]:
        """A picture stored in Frappe, only if the user may read its File record."""
        path = self._safe_file_path(file_url)
        frappe = _frappe()
        try:
            name = frappe.db.get_value("File", {"file_url": path, "is_folder": 0}, "name")
            if not name:
                raise FrappeError(404, "the file could not be fetched")
            doc = frappe.get_doc("File", name)
            if not self.ignore_permissions:
                doc.check_permission("read")
            data = doc.get_content()
        except FrappeError:
            raise
        except Exception as exc:
            raise _translate(exc) from None
        data = data.encode() if isinstance(data, str) else data
        if len(data) > MAX_FILE_BYTES:
            raise FrappeError(0, "the file is too large")
        mime = sniff_image(data)
        if mime is None:
            raise FrappeError(0, "the file is not a supported picture")
        return data, mime


def get_service_client() -> FrappeClient:
    """Structural lookups only (identity, roles, team, indexing); a purpose must be declared."""
    purpose = active_purpose()
    if _strict_user_login and purpose is None:
        raise ServicePurposeRequired()
    if purpose:
        log.debug("service access used for: %s", purpose)
    return FrappeClient(ignore_permissions=True)


def get_frappe_client() -> FrappeClient:
    """The client for reading a person's data: always the signed-in Frappe user."""
    holder = current_holder()
    if holder is None:
        if _strict_user_login:
            raise UserLoginRequired()
        return get_service_client()
    if holder.client is None:
        holder.client = FrappeClient()
    return holder.client
