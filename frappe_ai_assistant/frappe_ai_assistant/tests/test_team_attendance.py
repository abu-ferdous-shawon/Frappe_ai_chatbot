from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch

from frappe_ai_assistant.engine.agent import orchestrator
from frappe_ai_assistant.engine.agent.team_queries import team_question
from frappe_ai_assistant.engine.auth.security import UserContext
from frappe_ai_assistant.engine.frappe_client.client import FrappeError
from frappe_ai_assistant.engine.records import scope
from frappe_ai_assistant.engine.tools.hr import attendance
from frappe_ai_assistant.engine.tools.registry import load_all_tools


class TeamAttendanceSummaryTests(TestCase):
    def setUp(self):
        load_all_tools()
        self.user = UserContext("manager@example.test", "EMP-MANAGER")
        self.model = Mock()
        self.model.generate.side_effect = AssertionError("Team summaries do not need the model")
        roster = [{"name": "EMP-001", "employee_name": "Test Employee"},
                  {"name": "EMP-002", "employee_name": "Second Employee"}]
        self.client = Mock()
        self.client.get_all.return_value = [
            {"employee": "EMP-001", "employee_name": "Test Employee", "attendance_date": "2026-12-07", "status": "Present"},
            {"employee": "EMP-001", "employee_name": "Test Employee", "attendance_date": "2026-12-07", "status": "Present"},
            {"employee": "EMP-001", "employee_name": "Test Employee", "attendance_date": "2026-12-08", "status": "Absent"},
        ]
        for context in (
            patch.object(orchestrator, "datetime", Mock(now=Mock(return_value=datetime(2026, 12, 15)))),
            patch.object(orchestrator, "retrieve", side_effect=AssertionError("No metadata lookup needed")),
            patch.object(scope, "get_team", return_value=roster),
            patch.object(attendance, "get_frappe_client", return_value=self.client),
        ):
            context.start()
            self.addCleanup(context.stop)

    def test_banglish_and_english_use_same_signed_in_query(self):
        first = orchestrator.run_agent("Amar team er attendance summary dao.\\", self.user, llm=self.model)
        banglish_query = self.client.get_all.call_args
        second = orchestrator.run_agent("give me the attendance summary of my team", self.user, llm=self.model)
        self.assertEqual(banglish_query, self.client.get_all.call_args)
        self.assertIn(["employee", "in", ["EMP-001", "EMP-002"]], banglish_query.kwargs["filters"])
        self.assertIn(["docstatus", "=", 1], banglish_query.kwargs["filters"])
        self.assertIn(["attendance_date", ">=", "2026-11-16"], banglish_query.kwargs["filters"])
        self.assertIn(["attendance_date", "<=", "2026-12-15"], banglish_query.kwargs["filters"])
        self.assertEqual(first.tool_log[0]["tool"], "get_team_attendance_summary")
        self.assertIn("**uposthit:** 1 din (2026-12-07)", first.answer)
        self.assertIn("**Present:** 1 day (2026-12-07)", second.answer)
        self.assertIn("**Absent:** 1 day (2026-12-08)", second.answer)
        self.assertIn("Test Employee · `EMP-001`", second.answer)
        self.model.generate.assert_not_called()

    def test_explicit_bangla_range_and_permission_denial(self):
        question = "আমার টিমের হাজিরার সারাংশ ২০২৬-১২-০৭ থেকে ২০২৬-১২-১০ দাও"
        result = orchestrator.run_agent(question, self.user, llm=self.model)
        self.assertIn("টিমের হাজিরার সারাংশ (2026-12-07 – 2026-12-10)", result.answer)
        self.assertIn(["attendance_date", "<=", "2026-12-10"], self.client.get_all.call_args.kwargs["filters"])
        self.client.get_all.side_effect = FrappeError(403, "denied", error_type="PermissionError")
        result = orchestrator.run_agent(question, self.user, llm=self.model)
        self.assertIn("অনুমতি", result.answer)
        self.assertNotIn("EMP-001", result.answer)

    def test_does_not_capture_named_employee_or_export_requests(self):
        self.assertIsNone(team_question("Give me the attendance summary for Hasan in my team"))
        self.assertIsNone(team_question("Export the attendance summary of my team"))
