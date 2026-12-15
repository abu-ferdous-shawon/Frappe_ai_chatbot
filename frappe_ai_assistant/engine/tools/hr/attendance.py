import datetime
from collections import Counter, defaultdict

from frappe_ai_assistant.engine.frappe_client.client import get_frappe_client
from frappe_ai_assistant.engine.auth.security import AccessDenied, ToolInputError, UserContext, require_access
from frappe_ai_assistant.engine.records.scope import resolve_access
from frappe_ai_assistant.engine.registry import get_profile
from frappe_ai_assistant.engine.tools.common import resolve_range
from frappe_ai_assistant.engine.tools.registry import tool

MAX_DAYS = 93  # about three months per request


def _parse_date(value: str, label: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError:
        raise ToolInputError(
            f"{label} must be a real date written as YYYY-MM-DD."
        ) from None


@tool(
    name="get_attendance",
    requires_employee=True,
    description=(
        "Get attendance records (Present, Absent, On Leave, Half Day, Work From "
        "Home) for a date range, with counts per status. By default it covers "
        "the last 30 days. Use it for the logged-in person, or for one of their "
        "direct reports by passing that person's employee_id (find it with "
        "list_my_team). Maximum range is about three months."
    ),
    parameters={
        "type": "object",
        "properties": {
            "employee_id": {
                "type": "string",
                "description": "Employee ID such as HR-EMP-00001. Leave out for your own attendance.",
            },
            "from_date": {"type": "string", "description": "Start date, YYYY-MM-DD."},
            "to_date": {"type": "string", "description": "End date, YYYY-MM-DD."},
        },
    },
)
def get_attendance(ctx: UserContext, employee_id: str | None = None,
                   from_date: str | None = None, to_date: str | None = None) -> dict:
    # The access check comes FIRST, before any data is fetched.
    target = require_access(ctx, employee_id)

    end = _parse_date(to_date, "to_date") if to_date else datetime.date.today()
    start = (_parse_date(from_date, "from_date") if from_date
             else end - datetime.timedelta(days=29))
    if start > end:
        raise ToolInputError("from_date must not be after to_date.")
    if (end - start).days + 1 > MAX_DAYS:
        raise ToolInputError("Please ask for at most three months at a time.")

    frappe = get_frappe_client()
    rows = frappe.get_list(
        "Attendance",
        ["attendance_date", "status", "leave_type", "late_entry", "early_exit"],
        filters=[
            ["employee", "=", target],
            ["docstatus", "=", 1],  # submitted records only, not drafts or cancelled
            ["attendance_date", ">=", start.isoformat()],
            ["attendance_date", "<=", end.isoformat()],
        ],
        order_by="attendance_date asc",
        limit=MAX_DAYS * 2,
    )
    names = frappe.get_list("Employee", ["employee_name"],
                            filters={"name": target}, limit=1)

    return {
        "employee_id": target,
        "employee_name": (names[0]["employee_name"] or "").strip() if names else "",
        "from_date": start.isoformat(),
        "to_date": end.isoformat(),
        "summary": dict(Counter(r["status"] for r in rows)),
        "records": rows,
    }


@tool(
    name="get_team_attendance_summary",
    requires_employee=True,
    description="Get submitted attendance grouped by direct report and status for the requested dates.",
    parameters={"type": "object", "properties": {
        "from_date": {"type": "string", "description": "First date, YYYY-MM-DD."},
        "to_date": {"type": "string", "description": "Last date, YYYY-MM-DD."},
    }},
)
def get_team_attendance_summary(ctx: UserContext, from_date=None, to_date=None) -> dict:
    profile = get_profile()
    attendance = profile.enabled_types().get("attendance")
    if not attendance:
        raise AccessDenied("Team attendance is unavailable on this site.")
    access = resolve_access(ctx, profile, attendance, "team", None)
    start, end = resolve_range(None, from_date, to_date, default="30days")
    limit = profile.limits.max_rows
    rows = get_frappe_client().get_all(
        "Attendance", ["employee", "employee_name", "attendance_date", "status"],
        filters=[["employee", "in", list(access.employee_ids or ())], ["docstatus", "=", 1],
                 ["attendance_date", ">=", start.isoformat()], ["attendance_date", "<=", end.isoformat()]],
        order_by="attendance_date asc, name asc", max_rows=limit + 1,
    )
    if len(rows) > limit:
        return {"limit_exceeded": True}

    names = {}
    dates = defaultdict(lambda: defaultdict(set))
    for row in rows:
        employee = row.get("employee")
        if employee and row.get("status") and row.get("attendance_date"):
            if row.get("employee_name") or employee not in names:
                names[employee] = row.get("employee_name")
            dates[employee][row["status"]].add(row["attendance_date"])
    return {"count": len(rows), "employees": [
        {"employee": employee, "employee_name": names[employee], "statuses": [
            {"status": status, "dates": sorted(days)} for status, days in statuses.items()
        ]} for employee, statuses in sorted(dates.items(), key=lambda item: (names[item[0]] or item[0]).casefold())
    ]}
