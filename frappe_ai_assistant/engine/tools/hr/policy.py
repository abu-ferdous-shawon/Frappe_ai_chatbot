from pathlib import Path

from frappe_ai_assistant.engine.config import settings
from frappe_ai_assistant.engine.core.policy_index import PolicyIndex
from frappe_ai_assistant.engine.core.sites import current_site
from frappe_ai_assistant.engine.auth.security import ToolInputError, UserContext
from frappe_ai_assistant.engine.tools.registry import tool

PROJECT_ROOT = Path(__file__).resolve().parents[3]
_indexes: dict[str, PolicyIndex] = {}


def policy_folders() -> tuple[Path, ...]:
    directory = Path(settings.policy_dir).resolve()
    legacy = PROJECT_ROOT / current_site().name / "private" / "ai_assistant" / "policies"
    return (directory, legacy) if directory != legacy else (directory,)


def get_index() -> PolicyIndex:
    """One policy index per site: documents live in <site>/private/ai_assistant/policies."""
    name = current_site().name
    if name not in _indexes:
        _indexes[name] = PolicyIndex(*policy_folders())
    return _indexes[name]


def clear_policy_index() -> None:
    _indexes.clear()


@tool(
    name="search_hr_policy",
    requires_employee=True,
    description=(
        "Search the company's HR policy documents (leave policy, handbook, "
        "rules, procedures) and return the most relevant excerpts. "
        f"The documents are written in {settings.policy_language}: "
        "write the search words in that language, even if the person asked in "
        "another language. If the excerpts do not answer the question, search "
        "again with different words or a synonym (for example annual, earned "
        "and privilege leave may be the same thing), up to three searches."
    ),
    parameters={"type": "object", "properties": {
        "query": {"type": "string",
                  "description": "Search words, e.g. 'earned leave entitlement'."},
    }, "required": ["query"]},
)
def search_hr_policy(ctx: UserContext, query: str | None = None) -> dict:
    query = (query or "").strip()
    if not query:
        raise ToolInputError("Please say what to look for in the policies.")
    excerpts = get_index().search(query[:300])
    if not excerpts:
        return {"excerpts": [],
                "note": "No matching text was found in the policy documents."}
    return {"excerpts": [{"text": excerpt["text"]} for excerpt in excerpts]}
