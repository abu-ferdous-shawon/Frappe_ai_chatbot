"""Inside Frappe the caller is already authenticated (frappe.session.user), so there are no tokens to carry."""
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class Credentials:
    """Marker only. Frappe's own session is the credential; nothing secret is held here."""

    def __repr__(self) -> str:
        return "Credentials(<frappe session>)"


@dataclass
class _Holder:
    credentials: Credentials
    client: object | None = None


def _logged_in() -> bool:
    try:
        import frappe
        return bool(frappe.session and frappe.session.user and frappe.session.user != "Guest")
    except Exception:
        return False


_FALLBACK: list = []


def current_holder() -> _Holder | None:
    """One holder per request (kept on frappe.local) whenever a real user is signed in."""
    if not _logged_in():
        return None
    import frappe
    holder = getattr(frappe.local, "ai_assistant_holder", None)
    if holder is None or getattr(holder, "user", None) != frappe.session.user:
        holder = _Holder(Credentials())
        holder.user = frappe.session.user
        frappe.local.ai_assistant_holder = holder
    return holder


def service_account_chosen() -> bool:
    return False


@contextmanager
def use_credentials(credentials: Credentials | None):
    yield
