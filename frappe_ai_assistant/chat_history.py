"""Persistent transcripts. Every read and write is scoped to the active Frappe user."""
import frappe
from pypika import Order
from pypika.functions import Max, Min

from frappe_ai_assistant.engine.core.llm.base import Message
from frappe_ai_assistant.engine.core.masking import TOKEN_RE, Vault

DOCTYPE = "AI Assistant Chat Turn"
PAGE_SIZE = 25


def append(conversation_id: str, answer: str, *, question: str = "", image_count: int = 0) -> None:
    frappe.get_doc({
        "doctype": DOCTYPE,
        "chat_user": frappe.session.user,
        "conversation_id": conversation_id,
        "question": question,
        "answer": answer,
        "image_count": image_count,
    }).insert(ignore_permissions=True)


def _owned_turns():
    turn = frappe.qb.DocType(DOCTYPE)
    return turn, frappe.qb.from_(turn).where(turn.chat_user == frappe.session.user)


def conversations(before: int | None = None) -> dict:
    turn, owned = _owned_turns()
    latest = Max(turn.name)
    threads = owned.groupby(turn.conversation_id).select(
        turn.conversation_id, Min(turn.name).as_("first_turn"), latest.as_("latest_turn"),
    )
    if before is not None:
        threads = threads.having(latest < before)
    first = turn.as_("first_message")
    last = turn.as_("last_message")
    rows = (frappe.qb.from_(threads).join(first).on(first.name == threads.first_turn)
            .join(last).on(last.name == threads.latest_turn)
            .select(threads.conversation_id, threads.latest_turn, first.question, last.creation.as_("updated_at"))
            .orderby(threads.latest_turn, order=Order.desc).limit(PAGE_SIZE + 1).run(as_dict=True))
    page = rows[:PAGE_SIZE]
    return {
        "conversations": [{"id": row.conversation_id, "title": " ".join((row.question or "").split())[:80],
                           "updated_at": row.updated_at} for row in page],
        "before": str(page[-1].latest_turn) if len(rows) > PAGE_SIZE else None,
    }


def turns(conversation_id: str, before: int | None = None) -> dict:
    turn, owned = _owned_turns()
    query = owned.where(turn.conversation_id == conversation_id)
    if before is not None:
        query = query.where(turn.name < before)
    rows = (query.select(turn.name, turn.question, turn.answer, turn.image_count)
            .orderby(turn.name, order=Order.desc).limit(PAGE_SIZE + 1).run(as_dict=True))
    page = rows[:PAGE_SIZE]
    return {
        "turns": [{"question": row.question or "", "answer": row.answer or "", "image_count": row.image_count or 0}
                  for row in reversed(page)],
        "before": str(page[-1].name) if len(rows) > PAGE_SIZE else None,
    }


def recent_questions(conversation_id: str, limit: int) -> list[Message]:
    turn, owned = _owned_turns()
    questions = (owned.where((turn.conversation_id == conversation_id) & (turn.question != ""))
                 .select(turn.question).orderby(turn.name, order=Order.desc).limit(limit).run(pluck=True))
    vault = Vault()
    return [Message("user", TOKEN_RE.sub("[redacted]", vault.mask_typed(text))) for text in reversed(questions)]
