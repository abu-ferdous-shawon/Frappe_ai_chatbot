import re
from dataclasses import dataclass
from typing import Literal

from frappe_ai_assistant.engine.core.language import Language, detect_language
from frappe_ai_assistant.engine.indexer.alias_resolver import resembles_word

_INTENT_WORDS = re.compile(r"\b(apply (?:for )?(?:leave|pto)|take action|create|add|insert|update|edit|change|set|submit|cancel|delete|remove|approve|reject|amend|make)\b", re.I)
_READ_QUALIFIER = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would) (?:you|u)\s+)?(?:"
    r"(?:how|where|when|what|who|why|is|are|list|show|find|which|count|explain|summarize|check|tell|run|execute)\b)",
    re.I,
)
_OUTPUT = re.compile(r"\b(?:create|make|generate)\s+(?:(?:me|a|an|my|the|an? excel|a csv)\s+)*(?:report|csv|excel|spreadsheet|file)\b", re.I)
_REPORT_OUTPUT = re.compile(r"^(?:please\s+)?(?:create|make|export|generate)\b.*\b(?:csv|excel|spreadsheet|report|file)\s*[.!]?$", re.I)
_POLICY = re.compile(r"\b(?:policy|policies|handbook|entitlement|procedure|rules)\b|নীতিমালা|নীতি", re.I)
_SHIFT_REQUEST = r"shift (?:change )?requests?"
OWN_SHIFT_REQUEST = re.compile(
    rf"(?:(?:(?:please )?(?:show(?: me)?|list|get|check) my |my )?{_SHIFT_REQUEST}(?: status)?"
    rf"|(?:is|was|has) my {_SHIFT_REQUEST} (?:been )?(?:approved|rejected)"
    rf"|amar {_SHIFT_REQUEST}(?: (?:approv(?:e|ed)|reject(?:ed)?) "
    r"(?:hoise|hoiche|hoiseche|hoyese|hoyeche|hoyse|holo)(?: ki)?)?"
    r"|আমার শিফট (?:পরিবর্তনের )?আবেদন(?: (?:অনুমোদন|প্রত্যাখ্যান) (?:হয়েছে|হয়েছে|হলো)(?: কি)?)?)"
)
_BANGLISH_SHIFT_CREATE = re.compile(
    r"ami (?P<shift>[\w .'-]{1,100}? shift)(?:\s+|\s*-\s*)e jete chai\s*,?\s*"
    r"(?:(?:ekta|ekti) )?(?:shift )?request (?:dao|den|koro|korun)", re.I,
)
_SHORTCUTS = {
    "hello": {"hi", "hello", "hey", "good morning", "good afternoon", "good evening", "হ্যালো", "নমস্কার", "আসসালামু আলাইকুম", "assalamu alaikum"},
    "thanks": {"thanks", "thank you", "thanks a lot", "ধন্যবাদ", "dhonnobad"},
    "help": {"what can you do", "how can you help", "what can i ask you", "help", "what do you do"},
}
_REPLIES = {
    "hello": ("Hi! What can I help you with?", "হ্যালো! কী নিয়ে সাহায্য করতে পারি?", "Hello! Ki niye shahajjo korte pari?"),
    "thanks": ("You’re welcome!", "আপনাকে স্বাগতম!", "Apnake shagotom!"),
    "help": (
        "I can answer policy questions and look up Frappe records and reports your account can access.",
        "আমি নীতিমালা সম্পর্কে প্রশ্নের উত্তর দিতে এবং আপনার অনুমতিপ্রাপ্ত রেকর্ড ও রিপোর্ট খুঁজতে পারি।",
        "Ami policy niye proshner uttor dite pari ebong apnar access ache emon record o report khuje dite pari.",
    ),
    "write": (
        "I can look up records and explain the process. Making changes through chat requires the confirmation flow.",
        "আমি রেকর্ড খুঁজতে এবং প্রক্রিয়া বুঝিয়ে দিতে পারি। চ্যাট থেকে পরিবর্তন করতে নিশ্চিতকরণের ধাপ প্রয়োজন।",
        "Ami record khujte ebong process bujhiye dite pari. Chat theke poriborton korte confirmation lagbe.",
    ),
    "clarify_intent": (
        "What would you like me to look up or prepare in Frappe? Include the record or report name if you know it.",
        "ফ্রাপেতে কী খুঁজতে বা প্রস্তুত করতে চান? জানা থাকলে রেকর্ড বা রিপোর্টের নাম বলুন।",
        "Frappe-e ki khujte ba prostut korte chan? Jana thakle record ba report-er nam bolun.",
    ),
    "scope": (
        "Frappe denied access to that record or report for your account.",
        "আপনার অ্যাকাউন্ট দিয়ে এই রেকর্ড বা রিপোর্ট দেখার অনুমতি ফ্রাপে দেয়নি।",
        "Apnar account diye ei record ba report dekhar permission Frappe deyni.",
    ),
    "attendance_scope": (
        "You can only view or download attendance for yourself and your direct reports.",
        "আপনি শুধু নিজের এবং আপনার সরাসরি অধীনস্থ কর্মীদের হাজিরা দেখতে বা ডাউনলোড করতে পারবেন।",
        "Apni shudhu nijer ar apnar direct report-der hajira dekhte ba download korte parben.",
    ),
    "employee_required": (
        "Your Frappe login needs a linked active Employee record for this lookup.",
        "এই তথ্য দেখতে আপনার ফ্রাপে অ্যাকাউন্টের সঙ্গে একটি সক্রিয় কর্মী রেকর্ড যুক্ত থাকতে হবে।",
        "Ei tottho dekhte apnar Frappe login-er shathe ekta active Employee record link kora thakte hobe.",
    ),
    "shift_start_required": (
        "What date should the shift request start? Include an end date if the change is temporary.",
        "শিফট পরিবর্তন কোন তারিখ থেকে শুরু হবে? পরিবর্তনটি সাময়িক হলে শেষের তারিখও দিন।",
        "Shift request kon tarikh theke shuru hobe? Samoyik hole shesher tarikh-o din.",
    ),
    "retry": (
        "I couldn’t complete that query. Please check the record ID, report filters, or date range and try again.",
        "অনুরোধটি সম্পন্ন করতে পারিনি। রেকর্ড আইডি, রিপোর্ট ফিল্টার বা তারিখের সীমা দেখে আবার চেষ্টা করুন।",
        "Query ta shesh korte parini. Record ID, report filter ba tarikh dekhe abar try korun.",
    ),
    "read_failed": (
        "Frappe could not complete that read. Please try again shortly.",
        "ফ্রাপে রেকর্ডটি পড়তে পারেনি। কিছুক্ষণ পর আবার চেষ্টা করুন।",
        "Frappe record ta porte pareni. Kichukhon por abar try korun.",
    ),
    "photo_shown": (
        "Your employee photo is shown below.",
        "আপনার কর্মী প্রোফাইলের ছবি নিচে দেওয়া হয়েছে।",
        "Apnar employee photo niche dekhano hoyeche.",
    ),
    "photo_missing": (
        "There is no employee photo on record for you.",
        "আপনার কর্মী প্রোফাইলে কোনো ছবি নেই।",
        "Apnar employee record-e kono photo nei.",
    ),
    "photo_unavailable": (
        "Frappe could not load your employee photo.",
        "ফ্রাপে আপনার কর্মী প্রোফাইলের ছবি লোড করতে পারেনি।",
        "Frappe apnar employee photo load korte pareni.",
    ),
    "date_required": (
        "Which dates should I use? Enter the dates in YYYY-MM-DD format.",
        "কোন তারিখগুলো ব্যবহার করব? YYYY-MM-DD ফরম্যাটে তারিখ দিন।",
        "Kon tarikhgulo use korbo? YYYY-MM-DD format-e tarikh din.",
    ),
    "team_absence_dates": (
        "Which day or date range should I check for team absences? You can say today, yesterday, or give dates in YYYY-MM-DD format.",
        "টিমের অনুপস্থিতি কোন দিনের বা কোন সময়ের জন্য দেখতে চান? আজ, গতকাল, অথবা YYYY-MM-DD ফরম্যাটে তারিখ বলুন।",
        "Team-er onuposthiti kon din ba kon date range-er jonno dekhbo? Aj, gotokal, ba YYYY-MM-DD format-e tarikh bolun.",
    ),
}


@dataclass(frozen=True)
class Intent:
    kind: Literal["conversational", "erp_read", "erp_write"]
    reply: str | None = None


def requested_shift(question: str) -> str | None:
    text = " ".join(question.strip(" \t\r\n\\!?.।").split())
    match = _BANGLISH_SHIFT_CREATE.fullmatch(text)
    return match["shift"] if match else None


def normalize_write_verb(question: str) -> str:
    """Correct a probable opening action verb without changing field values."""
    match = re.match(r"\s*(?:please\s+)?(?:(?:can|could|would) (?:you|u)\s+)?([a-z]+)\s+", question, re.I)
    if not match or _INTENT_WORDS.search(match[1]):
        return question
    matches = [verb for verb in ("create", "update", "change") if resembles_word(match[1].casefold(), verb)]
    if len(matches) != 1:
        return question
    return question[:match.start(1)] + matches[0] + question[match.end(1):]


def localized(key: str, question: str, *, language: Language | None = None) -> str:
    language = language or detect_language(question)
    index = {"bangla": 1, "banglish": 2}.get(language, 0)
    if question.strip(" !?.").casefold() in {"dhonnobad", "assalamu alaikum"}:
        index = 2
    return _REPLIES[key][index]


def route_intent(question: str, *, has_image: bool = False) -> Intent:
    text = " ".join(question.casefold().strip(" !?.।").split())
    if not has_image:
        for key, phrases in _SHORTCUTS.items():
            if text in phrases:
                return Intent("conversational", localized(key, question))
    if OWN_SHIFT_REQUEST.fullmatch(text):
        return Intent("erp_read")
    if requested_shift(question):
        return Intent("erp_write", localized("write", question))
    if _INTENT_WORDS.search(normalize_write_verb(text)) and not _READ_QUALIFIER.search(text) and not (
        _OUTPUT.search(text) or _REPORT_OUTPUT.search(text)
    ):
        return Intent("erp_write", localized("write", question))
    if _POLICY.search(text) and not has_image:
        return Intent("conversational")
    if re.match(r"^(?:how|where) (?:do|can|should) i\b", text) and _INTENT_WORDS.search(text):
        return Intent("conversational")
    return Intent("erp_read")
