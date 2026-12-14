"""One-time confirmation tokens bound to the Frappe login and conversation."""
import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from frappe_ai_assistant.engine.auth.credentials import Credentials, current_holder
from frappe_ai_assistant.engine.auth.security import UserContext
from frappe_ai_assistant.engine.core.sites import current_site
from frappe_ai_assistant.engine.frappe_client.client import FrappeClient, FrappeError
from frappe_ai_assistant.engine.mutations.service import MutationFailure, PreparedMutation, frappe_failure, prepare_mutation

TTL_SECONDS = 300
MAX_PENDING = 256


@dataclass(frozen=True)
class Binding:
    site: str
    user: str
    conversation_id: str
    session: str


@dataclass(frozen=True)
class Pending:
    binding: Binding
    change: PreparedMutation
    expires: float
    expires_at: str

    def card(self, token: str) -> dict:
        request = self.change.request
        return {
            "token": token, "operation": request.operation, "doctype": request.doctype,
            "document_name": request.name, "changes": list(self.change.changes),
            "expires_at": self.expires_at,
        }


def _cache():
    from frappe_ai_assistant.engine.core.cache import get_cache
    return get_cache()


def _key(*parts: str) -> str:
    return "ai_assistant_pending|" + "|".join(parts)


class ConfirmationStore:
    """Pending changes live in Frappe's Redis cache so every worker sees them.

    One token per (site, user, conversation); it expires after TTL_SECONDS and can be taken once.
    """

    @staticmethod
    def _slot(binding: Binding) -> str:
        return _key("slot", binding.site, binding.user, binding.conversation_id)

    def issue(self, binding: Binding, change: PreparedMutation) -> dict:
        cache = _cache()
        token = secrets.token_urlsafe(32)
        expires_at = datetime.fromtimestamp(time.time() + TTL_SECONDS, timezone.utc).isoformat()
        pending = Pending(binding, change, time.time() + TTL_SECONDS, expires_at)
        old = cache.get_value(self._slot(binding))
        if old:
            cache.delete_value(_key("token", old))
        cache.set_value(_key("token", token), pending, expires_in_sec=TTL_SECONDS)
        cache.set_value(self._slot(binding), token, expires_in_sec=TTL_SECONDS)
        return pending.card(token)

    def pending_card(self, binding: Binding) -> dict | None:
        cache = _cache()
        token = cache.get_value(self._slot(binding))
        pending = cache.get_value(_key("token", token)) if token else None
        if pending is None or pending.binding != binding or pending.expires <= time.time():
            return None
        return pending.card(token)

    def take(self, binding: Binding, token: str) -> PreparedMutation:
        cache = _cache()
        key = _key("token", token)
        pending = cache.get_value(key)
        if pending is not None and pending.expires <= time.time():
            cache.delete_value(key)
            pending = None
        if pending is None or pending.binding != binding:      # a wrong session must not burn the token
            raise MutationFailure(409, "This confirmation is unavailable. Request a new proposal.")
        cache.delete_value(key)                                # single use, whatever happens next
        cache.delete_value(self._slot(binding))
        return pending.change


confirmations = ConfirmationStore()


def bind(user: UserContext, conversation_id: str, credentials: Credentials | None = None) -> Binding:
    """Bound to the Frappe session id, so another browser session cannot confirm this change."""
    import frappe
    sid = getattr(frappe.session, "sid", "") or ""
    if not sid or sid == "Guest" or frappe.session.user != user.user_id:
        raise MutationFailure(403, "Sign in with your own Frappe account to confirm a change.")
    identity = hashlib.sha256(f"{current_site().name}\0{sid}".encode()).hexdigest()
    return Binding(current_site().name, user.user_id, conversation_id, identity)


def execute_mutation(confirmation_token: str, user: UserContext, conversation_id: str,
                     client: FrappeClient, *, discard: bool = False) -> dict:
    holder = current_holder()
    if holder is None or holder.client is not client or not client.acts_as_user:
        raise MutationFailure(403, "Sign in with your own Frappe account to confirm a change.")

    entry = confirmations.take(bind(user, conversation_id, holder.credentials), confirmation_token)
    request = entry.request
    if discard:
        return {"state": "discarded", "operation": request.operation, "doctype": request.doctype,
                "document_name": request.name, "answer": "Change discarded."}
    try:
        latest = prepare_mutation(client, user, request)
    except FrappeError as exc:
        raise frappe_failure(exc) from None
    if latest.modified != entry.modified or latest.payload != entry.payload or latest.changes != entry.changes:
        raise MutationFailure(409, "The record or its schema changed after review. Request a new proposal.")

    name = request.name
    try:
        if request.operation == "create":
            name = client.create_document(request.doctype, entry.payload).get("name")
        elif request.operation == "delete":
            client.delete_document(request.doctype, name)
        else:
            client.update_document(request.doctype, name, entry.payload, modified=entry.modified)
    except FrappeError as exc:
        raise frappe_failure(exc, dispatched=True) from None

    operation = {"create": "Created", "update": "Updated", "submit": "Submitted",
                 "cancel": "Cancelled", "delete": "Deleted"}[request.operation]
    record = f" {name}" if isinstance(name, str) and name else ""
    return {"state": "executed", "operation": request.operation, "doctype": request.doctype,
            "document_name": name, "answer": f"{operation} {request.doctype}{record}."}
