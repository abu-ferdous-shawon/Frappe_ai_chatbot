"""Glue between Frappe requests and the engine: readiness, caches, conversation memory, rate limits."""
import frappe

from frappe_ai_assistant.engine.core.cache import get_cache

KEEP_USER_TURNS = 6
CONVERSATION_TTL = 6 * 60 * 60

_ready = False


def ensure_ready() -> None:
    """Once per worker process: register tools and require a real user for every Frappe read."""
    global _ready
    if _ready:
        return
    from frappe_ai_assistant.engine.frappe_client.client import enforce_user_login
    from frappe_ai_assistant.engine.tools.registry import load_all_tools
    load_all_tools()
    enforce_user_login(True)
    _ready = True


def clear_runtime_caches() -> None:
    """Called when settings change, so a new model, packs or profile take effect without a restart."""
    from frappe_ai_assistant.engine.core import llm
    from frappe_ai_assistant.engine.knowledge_packs import loader, redactor
    from frappe_ai_assistant.engine.registry import clear_profile_cache
    from frappe_ai_assistant.engine.tools.hr import policy
    for fn in (llm._build_llm, llm._groq, llm._cooldown, loader._configured_packs, redactor._policy):
        fn.cache_clear()
    clear_profile_cache()
    policy.clear_policy_index()


# ---------- conversation memory (Redis, so any worker can continue the chat) ----------

def _conv_key(user: str, conversation_id: str) -> str:
    return f"ai_assistant_conv|{user}|{conversation_id}"


def load_conversation(user: str, conversation_id: str):
    return get_cache().get_value(_conv_key(user, conversation_id))      # (history, form) or None


def save_conversation(user: str, conversation_id: str, history, form) -> None:
    get_cache().set_value(_conv_key(user, conversation_id), (history, form), expires_in_sec=CONVERSATION_TTL)


# ---------- rate limiting ----------

def hit(kind: str, user: str, limit: int) -> int:
    """Count one call in the current minute. Returns seconds to wait when over the limit, else 0."""
    if limit <= 0:
        return 0
    import time
    cache = get_cache()
    minute = int(time.time() // 60)
    key = cache.make_key(f"ai_assistant_rl|{kind}|{user}|{minute}")
    count = cache.incr(key)
    if count == 1:
        cache.expire(key, 70)
    return 0 if count <= limit else 60 - int(time.time() % 60)
