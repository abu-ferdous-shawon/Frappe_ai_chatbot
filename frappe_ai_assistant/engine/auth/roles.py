"""A person's roles, straight from Frappe (frappe.get_roles), which is what Frappe itself enforces."""
from dataclasses import dataclass

from frappe_ai_assistant.engine.auth.credentials import Credentials
from frappe_ai_assistant.engine.registry.models import norm

AUTOMATIC_ROLES = {"all", "guest", "desk user", "authenticated"}


@dataclass(frozen=True)
class RoleResult:
    roles: tuple[str, ...]
    source: str                    # "session" when read from Frappe, else "none"
    notes: tuple[str, ...] = ()


def _real(names) -> list[str]:
    seen, out = set(), []
    for name in names or ():
        name = str(name).strip()
        if name and norm(name) not in AUTOMATIC_ROLES and norm(name) not in seen:
            seen.add(norm(name))
            out.append(name)
    return out


def resolve_login_roles(user_id: str, credentials: Credentials | None = None) -> RoleResult:
    import frappe
    roles = _real(frappe.get_roles(user_id))
    return RoleResult(tuple(roles), "session" if roles else "none")


def clear_role_cache() -> None:
    pass


def resolve_roles(employee_id: str, credentials: Credentials | None = None, *, profile=None,
                  verified_login: str | None = None) -> RoleResult:
    import frappe
    login = verified_login
    if not login and employee_id:
        from frappe_ai_assistant.engine.registry import get_profile
        cfg = (profile or get_profile()).employee
        login = frappe.db.get_value(cfg.doctype, employee_id, cfg.user_field)
    return resolve_login_roles(login, credentials) if login else RoleResult((), "none", ("no linked login",))
