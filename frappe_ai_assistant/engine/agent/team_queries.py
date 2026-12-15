"""Recognize common self-service team questions and format verified results."""
import re
from datetime import date, timedelta
from unicodedata import normalize

from frappe_ai_assistant.engine.agent.query_rewriter import LOCAL_PERIODS, relative_period
from frappe_ai_assistant.engine.core.answer_language import translate_terms
from frappe_ai_assistant.engine.core.language import Language
from frappe_ai_assistant.engine.core.masking import BANGLA_DIGITS
from frappe_ai_assistant.engine.registry import get_profile

_TEAM = r"(?:আমার টিম(?:ের|ে)?|আমার দল(?:ের|ে)?|(?:amar|my) (?:team(?:e|er)?|direct reports?)(?: (?:e|er))?)"
_TEAM_ABSENCE = re.compile(rf"(?=.*{_TEAM})(?=.*(?:অ্যাবসেন্ট|এবসেন্ট|অনুপস্থিত|\b(?:absent|onuposthit|onuposthito)\b))")
_OTHER_ATTENDANCE = re.compile(r"\b(?:present|report|download|export)\b|(?<!অনু)উপস্থিত|রিপোর্ট")
_ATTENDANCE = r"(?:attendance|hajira|uposthiti|হাজিরার?|উপস্থিতির?)"
_SUMMARY = r"(?:summary|overview|hishab|hisab|saransho|সারাংশ|হিসাব)"
_TEAM_SUMMARY = re.compile(
    rf"(?:{_TEAM}(?:['’]s)? {_ATTENDANCE} {_SUMMARY}|{_ATTENDANCE} {_SUMMARY} (?:of|for) {_TEAM}"
    rf"|{_SUMMARY} of {_TEAM}(?:['’]s)? {_ATTENDANCE})(?=$|[\s,.!?।])"
)
_EXPORTED_OR_REQUESTED = re.compile(r"\b(?:download|export|regularization|requests?)\b|রিপোর্ট|আবেদন")
_ROSTER = re.compile(
    rf"(?:{_TEAM} (?:(?:এমপ্লয়ি|এমপ্লয়ি|এমপ্লয়ী|কর্মী|সদস্য)(?:দের)? )?"
    r"(?:নাম(?:(?: আর| ও| এবং) (?:আইডি|আইডিগুলো))?|আইডি|কে কে আছে)(?: (?:দাও|দিন|দেখাও|দেখান|বলুন))?"
    rf"|{_TEAM} (?:(?:employee|member)s?(?: der)? )?(?:nam|naam|name)(?: (?:ar|r|o|and) ids?)?(?: (?:dao|den|dekhao|dekhan|bolo))?"
    rf"|(?:show(?: me)?|list|give me) (?:the )?(?:names and ids (?:of|for) )?{_TEAM}(?: members)?"
    r"|who reports (?:directly )?to me|amar team(?: e)? kara ache)"
)
_DATE = r"\d{4}-\d{2}-\d{2}"
_DATE_ONLY = re.compile(rf"(?:on |from )?{_DATE}(?: (?:to|through|থেকে|theke|–) {_DATE})?(?: (?:পর্যন্ত|porjonto))?")
_RECENT_DAYS = re.compile(r"(?:\b(?:last|past|goto) |গত )(?P<days>[0-9]{1,3}) (?:days?\b|din\b|দিন)")
_RELATIVE_ONLY = {"today", "yesterday", "tomorrow", "this week", "last week", "this month", "last month", *LOCAL_PERIODS}


def team_question(question: str) -> str | None:
    text = _clean(question)
    if _TEAM_SUMMARY.search(text) and not _EXPORTED_OR_REQUESTED.search(text):
        return "summary"
    if _TEAM_ABSENCE.match(text) and not _OTHER_ATTENDANCE.search(text):
        return "absence"
    if _ROSTER.fullmatch(text):
        return "roster"
    return None


def _clean(question: str) -> str:
    return " ".join(normalize("NFC", question).casefold().strip(" \\!?.।\n\r\t").translate(BANGLA_DIGITS).split())


def is_date_reply(question: str) -> bool:
    text = _clean(question)
    return text in _RELATIVE_ONLY or bool(_DATE_ONLY.fullmatch(text) or _RECENT_DAYS.fullmatch(text))


def absence_period(question: str, today: date) -> tuple[str, str] | None:
    text = _clean(question)
    dates = re.findall(_DATE, text)
    if not dates:
        return relative_period(text, today)
    if len(dates) > 2 or (len(dates) == 1 and re.search(r"\bfrom\b|(?:থেকে|theke)\s*$", text)):
        return None
    try:
        start, end = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
    except ValueError:
        return None
    return (start.isoformat(), end.isoformat()) if start <= end else None


def summary_period(question: str, today: date) -> tuple[str, str] | None:
    text = _clean(question)
    if re.search(_DATE, text):
        return absence_period(text, today)
    if recent := _RECENT_DAYS.search(text):
        days = int(recent["days"])
        return ((today - timedelta(days=days - 1)).isoformat(), today.isoformat()) if days else None
    period = absence_period(text, today)
    if period or re.search(r"\d|<from>|<to>|<date>", text):
        return period
    return (today - timedelta(days=29)).isoformat(), today.isoformat()


_TEAM_LABELS = {
    "other": (
        "Your direct reports", "No active direct reports were found.", "Recorded absences",
        "No absence records were visible for this period.",
        "More records are available. Ask for a shorter date range to see them.",
    ),
    "bangla": (
        "আপনার সরাসরি অধীনস্থ কর্মীরা", "আপনার সরাসরি অধীনে কোনো সক্রিয় কর্মী পাওয়া যায়নি।", "নথিভুক্ত অনুপস্থিতি",
        "এই সময়ের জন্য অনুপস্থিতির কোনো রেকর্ড পাওয়া যায়নি।", "আরও রেকর্ড আছে। সেগুলো দেখতে ছোট একটি তারিখের পরিসর দিন।",
    ),
    "banglish": (
        "Apnar direct reports", "Apnar kono active direct report pawa jayni.", "Record-e thaka onuposthiti",
        "Ei shomoyer jonno onuposthitir kono record pawa jayni.", "Aro record ache. Segulo dekhte chhoto ekta date range din.",
    ),
}


def format_roster(rows: list[dict], language: Language) -> str:
    title, empty, *_ = _TEAM_LABELS[language]
    name_field = get_profile().employee.name_field
    lines = [_employee_line(row.get(name_field), row.get("name")) for row in rows if row.get("name") or row.get(name_field)]
    return f"**{title}**\n\n" + "\n".join(lines) if lines else empty


def format_absences(result: dict, language: Language, period: tuple[str, str]) -> str:
    _, _, title, empty, more = _TEAM_LABELS[language]
    dates = " – ".join(dict.fromkeys(period))
    lines = []
    for row in result.get("records", ()):
        employee = _employee_line(row.get("employee_name"), row.get("employee"))
        lines.append(f"{employee} · {row['attendance_date']}" if row.get("attendance_date") else employee)
    body = "\n".join(dict.fromkeys(lines)) or empty
    if result.get("truncated"):
        body += f"\n\n{more}"
    return f"**{title} ({dates})**\n\n{body}"


_SUMMARY_LABELS = {
    "other": ("Team attendance summary", "No submitted attendance records were visible for this period.",
              "There are too many attendance records to summarize at once. Please choose a shorter date range.", "days"),
    "bangla": ("টিমের হাজিরার সারাংশ", "এই সময়ের জন্য জমা দেওয়া হাজিরার কোনো রেকর্ড পাওয়া যায়নি।",
              "একসঙ্গে সারাংশ দেখানোর মতো অনেক রেকর্ড আছে। আরও ছোট একটি তারিখের পরিসর দিন।", "দিন"),
    "banglish": ("Team-er attendance summary", "Ei shomoyer jonno submit kora kono attendance record pawa jayni.",
                 "Record beshi ache. Chhoto ekta date range din.", "din"),
}


def format_attendance_summary(result: dict, language: Language, period: tuple[str, str]) -> str:
    title, empty, too_many, day_label = _SUMMARY_LABELS[language]
    if result.get("limit_exceeded"):
        return too_many
    dates = " – ".join(dict.fromkeys(period))
    sections = [f"**{title} ({dates})**"]
    for employee in result.get("employees", ()):
        name = _employee_line(employee.get("employee_name"), employee.get("employee")).removeprefix("- ")
        lines = [f"#### {name}"]
        for status in employee.get("statuses", ()):
            days = status["dates"]
            label = translate_terms(status["status"], language)
            unit = "day" if language == "other" and len(days) == 1 else day_label
            lines.append(f"- **{label}:** {len(days)} {unit} ({', '.join(days)})")
        sections.append(lines[0] + "\n\n" + "\n".join(lines[1:]))
    if len(sections) == 1:
        sections.append(empty)
    return "\n\n".join(sections)


def _employee_line(name: str | None, employee_id: str | None) -> str:
    fields = [" ".join(name.split())] if name else []
    if employee_id:
        fields.append(f"`{employee_id}`")
    return "- " + " · ".join(fields)
