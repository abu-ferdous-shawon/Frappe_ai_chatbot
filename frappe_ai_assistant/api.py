"""Whitelisted endpoints for the chat widget. Everything runs as frappe.session.user.

Frappe authenticates the request (session cookie or API token) and applies CSRF protection;
the engine then reads and writes only through Frappe's permission-checked APIs.
"""
import base64
import binascii
import hashlib
import json
import logging
import re
import time
import uuid

import frappe
import frappe.utils
from frappe import _
from pydantic import ValidationError

from frappe_ai_assistant import chat_history, runtime
from frappe_ai_assistant.engine.agent.orchestrator import run_agent
from frappe_ai_assistant.engine.auth.credentials import Credentials
from frappe_ai_assistant.engine.auth.security import AccessDenied, UserContext, has_role, resolve_context
from frappe_ai_assistant.engine.config import settings
from frappe_ai_assistant.engine.core import audit, speech
from frappe_ai_assistant.engine.core.answer_text import strip_source_references
from frappe_ai_assistant.engine.core.llm.base import ImageData, LLMBusy, LLMError, Message
from frappe_ai_assistant.engine.core.masking import TOKEN_RE
from frappe_ai_assistant.engine.core.media import get_picture
from frappe_ai_assistant.engine.core.reports import get_report, require_export_permission
from frappe_ai_assistant.engine.core.sites import current_site
from frappe_ai_assistant.engine.core.turn_trace import TurnTrace, capture_turn
from frappe_ai_assistant.engine.frappe_client.client import FrappeError, get_frappe_client
from frappe_ai_assistant.engine.mutations import record_form
from frappe_ai_assistant.engine.mutations.confirmation import bind, confirmations, execute_mutation
from frappe_ai_assistant.engine.mutations.service import (
    MutationFailure, MutationRequest, frappe_failure, prepare_mutation,
)

log = logging.getLogger("hr_ai.api")

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGES = 3
MAX_MESSAGE_CHARS = 1000
IMAGE_TYPES = {
    "image/jpeg": (b"\xff\xd8\xff",), "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/gif": (b"GIF87a", b"GIF89a"), "image/webp": (),
}
_ERRORS: dict[int, type] = {}
_CONVERSATION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


# ---------- helpers ----------

def _fail(status: int, message: str, *, skip_error_log: bool = False):
    """Stop the request with an HTTP status the widget understands (message arrives as 'detail')."""
    cls = _ERRORS.get(status)
    if cls is None:
        cls = _ERRORS[status] = type(f"AIAssistantError{status}", (frappe.ValidationError,),
                                     {"http_status_code": status})
    if skip_error_log:
        error = cls(message)
        error.skip_error_log = True
        frappe.throw(message, exc=error)
    else:
        frappe.throw(message, exc=cls)


def _guard() -> None:
    if frappe.session.user == "Guest":
        _fail(401, _("Please sign in first."))
    if not settings.enabled:
        _fail(403, _("The AI Assistant is switched off on this site."))
    runtime.ensure_ready()


def _context() -> UserContext:
    """Who is asking: the signed-in login, its Employee when there is one, and its Frappe roles."""
    user = frappe.session.user
    try:
        return resolve_context(user, Credentials())
    except AccessDenied:
        raise
    except FrappeError:        # e.g. no Employee DocType on this site: still a valid ERP user
        from frappe_ai_assistant.engine.auth.roles import resolve_login_roles
        found = resolve_login_roles(user)
        return UserContext(user, None, found.roles, found.source)


def _limit(kind: str, ctx: UserContext) -> None:
    wait = runtime.hit(kind, ctx.user_id, settings.rate_limit_chat_per_minute)
    if wait:
        _fail(429, _("You are sending messages too quickly. Please wait {0} seconds.").format(wait))


def _bool(value) -> bool:
    return value in (True, 1, "1", "true", "True")


def _decode_images(raw) -> list[ImageData]:
    items = json.loads(raw) if isinstance(raw, str) and raw else (raw or [])
    if len(items) > MAX_IMAGES:
        _fail(422, _("Attach at most {0} images.").format(MAX_IMAGES))
    out = []
    for item in items:
        mime, data = item.get("mime_type"), item.get("data", "")
        if mime not in IMAGE_TYPES or not data or len(data) > 6_000_000:
            _fail(422, _("The attached file is not a valid image."))
        try:
            blob = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            _fail(422, _("An attached image could not be read."))
        if len(blob) > MAX_IMAGE_BYTES:
            _fail(413, _("An attached image is too large (limit 4 MB)."))
        ok = (blob[:4] == b"RIFF" and blob[8:12] == b"WEBP") if mime == "image/webp" \
            else any(blob.startswith(sig) for sig in IMAGE_TYPES[mime])
        if not ok:
            _fail(422, _("The attached file is not a valid image."))
        out.append(ImageData(mime, blob))
    return out


def _signed_in_history(messages: list[Message]) -> list[Message]:
    """Keep question context only; never carry Frappe results into another turn."""
    return [Message("user", TOKEN_RE.sub("[redacted]", m.text))
            for m in messages if m.role == "user"][-runtime.KEEP_USER_TURNS:]


def _check_conversation_id(conversation_id: str) -> None:
    if not _CONVERSATION_ID.fullmatch(conversation_id):
        _fail(422, _("Invalid conversation."))


def _remember_reply(response: dict, question: str, image_count: int = 0) -> dict:
    lines = [response["answer"]]
    lines.extend(_("Report generated: {0}").format(file["name"]) for file in response.get("files", ()))
    if response.get("pictures"):
        lines.append(_("The assistant displayed an image."))
    chat_history.append(response["conversation_id"], "\n\n".join(filter(None, lines)),
                        question=question, image_count=image_count)
    return response


def _card(card: dict) -> dict:
    return {**card, "changes": [dict(c) for c in card["changes"]]}


def _audit_chat(ctx, cid, message, images, status, started, trace, result=None) -> int:
    latency = round((time.monotonic() - started) * 1000)
    if status != "ok":
        trace.error("chat", status)
    calls = trace.tool_calls or [audit.tool_entry(t) for t in (result.tool_log if result else [])]
    audit.record(
        "chat", site=current_site().name, user=ctx.user_id, employee=ctx.employee_id,
        roles=list(ctx.roles), role_source=ctx.role_source, conversation=cid, session_id=cid,
        status=status, duration_ms=latency, latency_ms=latency, message_chars=len(message), images=images,
        rewritten_query=trace.query_summary(), matched_doctypes=trace.matched_doctypes,
        matched_reports=trace.matched_reports, tools=calls, tool_calls=calls,
        retry_count=trace.retry_count, error_trace=trace.error_trace,
        files=len(result.files) if result else 0, pictures=len(result.pictures) if result else 0)
    return latency


def _debug(debug, ctx, cid, trace, latency):
    if not (debug and ctx.role_source == "session" and has_role(ctx, ("System Manager",))):
        return None
    return {"session_id": cid, "rewritten_query": trace.query_summary(verified_only=True),
            "schemas": trace.schemas, "reports": trace.reports, "tool_calls": trace.tool_calls,
            "retry_count": trace.retry_count, "latency_ms": latency, "error_trace": trace.error_trace}


_PROPOSAL_REPLIES = {"reviewed", "i reviewed it", "confirm", "yes confirm", "yes", "discard"}


# ---------- chat ----------

@frappe.whitelist(methods=["GET"])
def welcome():
    _guard()
    try:
        name = _context().display_name
    except AccessDenied:
        name = ""
    sid = getattr(frappe.session, "sid", "")
    login_key = hashlib.sha256(f"ai-assistant-welcome:{sid}".encode()).hexdigest() if sid else None
    return {"display_name": name or frappe.utils.get_fullname(frappe.session.user), "login_key": login_key}


@frappe.whitelist(methods=["GET"])
def conversations(before: int | None = None):
    _guard()
    return chat_history.conversations(before)


@frappe.whitelist(methods=["GET"])
def conversation_history(conversation_id: str, before: int | None = None):
    _guard()
    _check_conversation_id(conversation_id)
    return chat_history.turns(conversation_id, before)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def speech_config():
    return {"enabled": bool(frappe.session.user != "Guest" and settings.enabled
                            and settings.speech_enabled and settings.gemini_api_key.get_secret_value().strip())}


@frappe.whitelist(methods=["POST"])
def transcribe():
    _guard()
    user = frappe.session.user
    started = time.monotonic()
    byte_count = frappe.request.content_length or 0
    duration = None
    lang = frappe.form_dict.get("lang", "auto")
    valid_lang = lang in ("auto", "bn", "en")
    style = "Banglish" if settings.speech_output_style == "Banglish" else "Auto"
    status = 500

    def reject(code: int, message: str):
        nonlocal status
        status = code
        _fail(code, message, skip_error_log=True)

    try:
        if not settings.speech_enabled:
            reject(403, _("Voice input is switched off on this site."))
        wait = runtime.hit("speech", user, settings.speech_rate_per_minute)
        if wait:
            reject(429, _("You are sending recordings too quickly. Try again in {0} seconds.").format(wait))
        if byte_count > speech.MAX_AUDIO_BYTES:
            reject(413, _("The recording is too large. The limit is 4 MB."))
        if not valid_lang:
            reject(422, _("Choose auto, bn, or en for the recording language."))
        if frappe.request.mimetype != "audio/wav":
            reject(422, _("Send the recording as audio/wav."))
        data = frappe.request.get_data()
        byte_count = len(data)
        if byte_count > speech.MAX_AUDIO_BYTES:
            reject(413, _("The recording is too large. The limit is 4 MB."))
        try:
            duration, _rms = speech.read_wav_info(data)
        except speech.SpeechInputError as exc:
            reject(422, _(str(exc)))

        model = settings.speech_model.strip() or settings.llm_model.strip() or settings.gemini_model
        try:
            text = speech.transcribe(data, lang, style, settings.gemini_api_key.get_secret_value().strip(), model)
        except speech.SpeechUnavailable as exc:
            reason = str(exc)
        else:
            status = 200
            return {"text": text}
        # The sanitized message is logged after leaving the provider exception context.
        frappe.log_error(title="AI Assistant: speech error", message=reason, defer_insert=True)
        reject(503, _("Voice input is unavailable right now."))
    finally:
        audit.record("speech", user=user, bytes=byte_count, duration_seconds=duration,
                     lang=lang if valid_lang else "invalid", style=style, status=status,
                     latency_ms=round((time.monotonic() - started) * 1000))


@frappe.whitelist(methods=["POST"])
def chat(message: str, conversation_id: str | None = None, images=None, debug=0,
         guided_create=0, guided_forms=0):
    _guard()
    message = (message or "").strip()
    if not message or len(message) > MAX_MESSAGE_CHARS:
        _fail(422, _("Write a message of up to {0} characters.").format(MAX_MESSAGE_CHARS))
    if conversation_id:
        _check_conversation_id(conversation_id)
    try:
        ctx = _context()
    except AccessDenied as exc:
        _fail(403, str(exc))
    started, trace = time.monotonic(), TurnTrace()
    cid = conversation_id or uuid.uuid4().hex
    _limit("chat", ctx)
    decoded = _decode_images(images)
    guided_create, guided_forms = _bool(guided_create), _bool(guided_forms)

    saved = runtime.load_conversation(ctx.user_id, cid)
    saved_form = saved[1] if saved else None

    if (saved_form and (guided_forms or guided_create) and not decoded
            and record_form.is_form_follow_up(message)):
        trace.intent = "record_form"
        trace.matched_doctypes = [saved_form.doctype]
        latency = _audit_chat(ctx, cid, message, 0, "ok", started, trace)
        return _remember_reply({"answer": _("Continue filling in the {0} form.").format(saved_form.doctype),
                                "conversation_id": cid, "form": saved_form.model_dump(mode="json"),
                                "files": [], "pictures": [],
                                "debug": _debug(_bool(debug), ctx, cid, trace, latency)}, message)

    reply = " ".join(message.casefold().strip().rstrip(".!").replace(",", " ").split())
    if conversation_id and not decoded and reply in _PROPOSAL_REPLIES:
        pending = confirmations.pending_card(bind(ctx, cid))
        if pending is not None:
            trace.intent = "confirmation"
            trace.matched_doctypes = [pending["doctype"]]
            latency = _audit_chat(ctx, cid, message, 0, "ok", started, trace)
            return _remember_reply({"answer": _("Click Confirm {0} below to apply the change or Discard to dismiss it.")
                                    .format(pending["operation"]), "conversation_id": cid,
                                    "confirmation": _card(pending), "files": [], "pictures": [],
                                    "debug": _debug(_bool(debug), ctx, cid, trace, latency)}, message)

    history = chat_history.recent_questions(cid, runtime.KEEP_USER_TURNS) if conversation_id else []
    if not history and saved:
        history = _signed_in_history(saved[0])
    options = {}
    if guided_create or guided_forms:
        options["guided_create"] = True
    if guided_forms:
        options["guided_update"] = True
    try:
        with capture_turn(trace):
            result = run_agent(message, ctx, history=history, vault=None, images=decoded, **options)
    except LLMBusy:
        _audit_chat(ctx, cid, message, len(decoded), "llm_busy", started, trace)
        _fail(503, _("The assistant is busy right now. Please try again in a minute."))
    except LLMError:
        log.error("LLM failure for %s", ctx.user_id)
        _audit_chat(ctx, cid, message, len(decoded), "llm_error", started, trace)
        _fail(503, _("The assistant is unavailable right now. Please try again."))
    except Exception:
        _audit_chat(ctx, cid, message, len(decoded), "internal_error", started, trace)
        raise

    form = result.record_form.model_copy(update={"payload": {}}) if result.record_form else None
    runtime.save_conversation(ctx.user_id, cid, _signed_in_history(result.messages), form)

    card = None
    if result.mutation:
        try:
            card = _card(confirmations.issue(bind(ctx, cid), result.mutation))
        except MutationFailure as exc:
            _audit_chat(ctx, cid, message, len(decoded), "proposal_rejected", started, trace, result)
            _fail(exc.status, str(exc))
        audit.record("mutation", decision="propose", state="pending", site=current_site().name,
                     user=ctx.user_id, conversation=cid, operation=card["operation"], doctype=card["doctype"])
    latency = _audit_chat(ctx, cid, message, len(decoded), "ok", started, trace, result)
    response = {"answer": strip_source_references(result.answer), "conversation_id": cid,
                "files": [dict(f) for f in result.files], "pictures": [dict(p) for p in result.pictures]}
    if card:
        response["confirmation"] = card
    if result.record_form:
        response["form"] = result.record_form.model_dump(mode="json")
    if dbg := _debug(_bool(debug), ctx, cid, trace, latency):
        response["debug"] = dbg
    return _remember_reply(response, message, len(decoded))


# ---------- guided forms and confirmations ----------

def _writes_guard() -> UserContext:
    _guard()
    if not settings.enable_writes:
        _fail(403, _("Changes through the assistant are switched off on this site."))
    try:
        return _context()
    except AccessDenied as exc:
        _fail(403, str(exc))


def _failure(exc):
    if isinstance(exc, FrappeError):
        exc = frappe_failure(exc)
    _fail(exc.status, str(exc))


@frappe.whitelist(methods=["GET"])
def record_form_schema(doctype: str, operation: str = "create", name: str | None = None):
    ctx = _writes_guard()
    try:
        return record_form.form_schema(get_frappe_client(), ctx, doctype, operation, name)
    except (FrappeError, MutationFailure) as exc:
        _failure(exc)


@frappe.whitelist(methods=["GET"])
def record_form_choices(doctype: str, field: str, q: str = "", company: str | None = None,
                        start: int = 0, operation: str = "create"):
    ctx = _writes_guard()
    _limit("form", ctx)
    try:
        return {"choices": record_form.link_choices(get_frappe_client(), ctx, doctype, field,
                                                    (q or "").strip()[:140], company, int(start), operation)}
    except (FrappeError, MutationFailure) as exc:
        _failure(exc)


@frappe.whitelist(methods=["GET"])
def record_form_records(doctype: str, q: str = "", start: int = 0):
    ctx = _writes_guard()
    _limit("form", ctx)
    try:
        return {"choices": record_form.draft_choices(get_frappe_client(), ctx, doctype,
                                                     (q or "").strip()[:140], int(start))}
    except (FrappeError, MutationFailure) as exc:
        _failure(exc)


@frappe.whitelist(methods=["POST"])
def propose_record(doctype: str, payload, operation: str = "create", name: str | None = None,
                   modified: str | None = None, conversation_id: str | None = None):
    ctx = _writes_guard()
    _limit("chat", ctx)
    if conversation_id:
        _check_conversation_id(conversation_id)
    cid = conversation_id or uuid.uuid4().hex
    payload = json.loads(payload) if isinstance(payload, str) else (payload or {})
    try:
        request = MutationRequest(operation=operation, doctype=doctype, name=name, payload=payload)
    except ValidationError:
        _fail(422, _("Check the field values and table rows."))
    try:
        prepared = prepare_mutation(get_frappe_client(), ctx, request)
        if operation == "update" and prepared.modified != modified:
            raise MutationFailure(409, "The record changed after the edit form loaded. "
                                       "Close this form and reopen the record.")
        card = _card(confirmations.issue(bind(ctx, cid), prepared))
    except (FrappeError, MutationFailure) as exc:
        _failure(exc)
    audit.record("mutation", decision="propose", state="pending", site=current_site().name,
                 user=ctx.user_id, conversation=cid, operation=card["operation"], doctype=card["doctype"])
    chat_history.append(cid, _("Prepared a change to {0} for review.").format(card["doctype"]))
    return {"conversation_id": cid, "confirmation": card}


@frappe.whitelist(methods=["POST"])
def confirm(token: str, conversation_id: str, decision: str):
    ctx = _writes_guard()
    _check_conversation_id(conversation_id)
    if decision not in ("confirm", "discard"):
        _fail(422, _("Unknown decision."))
    _limit("chat", ctx)
    event = {"site": current_site().name, "user": ctx.user_id,
             "conversation": conversation_id, "decision": decision}
    try:
        result = execute_mutation(token, ctx, conversation_id, get_frappe_client(), discard=decision == "discard")
    except MutationFailure as exc:
        frappe.db.rollback()
        audit.record("mutation", **event, state="rejected", status=exc.status)
        _fail(exc.status, str(exc))
    audit.record("mutation", **event, state=result["state"],
                 operation=result["operation"], doctype=result["doctype"])
    chat_history.append(conversation_id, result["answer"])
    return result


# ---------- downloads ----------

@frappe.whitelist(methods=["GET"])
def download_report(report_id: str):
    _guard()
    ctx = _context()
    stored = get_report(report_id, ctx.user_id)         # only the person who asked gets it
    if stored is None:
        audit.record("download", kind="report", user=ctx.user_id, status="not_found")
        _fail(404, _("This report is no longer available."))
    try:
        require_export_permission(stored.permission_doctype)
    except AccessDenied as exc:
        _fail(403, str(exc))
    except FrappeError:
        _fail(403, _("Frappe denied access to this export."))
    audit.record("download", kind="report", user=ctx.user_id, status="ok")
    frappe.local.response.filename = stored.name
    frappe.local.response.filecontent = stored.path.read_bytes()
    frappe.local.response.type = "download"


@frappe.whitelist(methods=["GET"])
def picture(picture_id: str):
    _guard()
    found = get_picture(picture_id, frappe.session.user)
    audit.record("download", kind="picture", user=frappe.session.user, status="ok" if found else "not_found")
    if found is None:
        _fail(404, _("This picture is no longer available."))
    frappe.local.response.filename = found.name
    frappe.local.response.filecontent = found.data
    frappe.local.response.type = "download"
    frappe.local.response.display_content_as = "inline"


# ---------- index administration ----------

def _admin():
    frappe.only_for("System Manager")


@frappe.whitelist(methods=["POST"])
def sync_index(force: int = 0):
    _admin()
    frappe.enqueue("frappe_ai_assistant.tasks.sync_metadata_index", queue="long", timeout=3600,
                   force=_bool(force), job_id=f"ai_assistant_index::{frappe.local.site}", deduplicate=True)
    return _("Index build queued. It runs in the background and can take a few minutes.")


@frappe.whitelist()
def index_status() -> str:
    _admin()
    from frappe_ai_assistant.engine.indexer.sync import index_status as status
    try:
        info = status(current_site())
    except Exception as exc:
        return f"No index yet ({type(exc).__name__}). Use Index > Build / refresh index."
    return ", ".join(f"{k}: {v}" for k, v in info.items() if isinstance(v, (str, int, float)))
