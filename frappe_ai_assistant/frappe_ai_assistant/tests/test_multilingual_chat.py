import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from frappe_ai_assistant.engine.agent import orchestrator
from frappe_ai_assistant.engine.agent.query_rewriter import interpret_question
from frappe_ai_assistant.engine.agent.retriever import ReadContext
from frappe_ai_assistant.engine.agent.retry_handler import ReadRetry
from frappe_ai_assistant.engine.auth.security import UserContext
from frappe_ai_assistant.engine.core.llm.base import ImageData, LLMError, LLMResponse, Message, ToolCall
from frappe_ai_assistant.engine.core.turn_trace import TurnTrace, capture_turn
from frappe_ai_assistant.engine.frappe_client.client import FrappeError
from frappe_ai_assistant.engine.tools.hr import profile
from frappe_ai_assistant.engine.tools.registry import ToolExecution, load_all_tools


def interpreted(language, intent, english):
    return LLMResponse(text=json.dumps({"language": language, "intent": intent, "english": english}))


class MultilingualChatTests(TestCase):
    def setUp(self):
        self.ctx = UserContext("manager@example.test", "EMP-001")
        self.client = Mock()
        self.model = Mock()
        for patcher in (
            patch.object(orchestrator, "current_holder", return_value=object()),
            patch.object(orchestrator, "current_site", return_value=SimpleNamespace(name="local.test")),
            patch.object(orchestrator, "get_frappe_client", return_value=self.client),
            patch.object(orchestrator, "settings", SimpleNamespace(enable_writes=True)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_unrecognized_banglish_uses_english_metadata_and_original_question(self):
        question = "Stock Ledger ta ekjholok dekhte parum?"
        self.model.generate.return_value = interpreted("banglish", "lookup", "Show the Stock Ledger report.")
        context = ReadContext(self.client, self.ctx, reports={"Stock Ledger": {"filters": []}})
        trace = TurnTrace()
        with (patch.object(orchestrator, "retrieve", return_value=context) as retrieve,
              patch.object(orchestrator, "run_tool_loop") as run,
              capture_turn(trace)):
            orchestrator.run_agent(question, self.ctx, llm=self.model)
        self.assertIn("Show the Stock Ledger report.", retrieve.call_args.args[-1])
        self.assertEqual(run.call_args.args[0], question)
        self.assertIn("run_frappe_report", run.call_args.kwargs["allowed_tools"])
        self.assertEqual(run.call_args.kwargs["response_language"], "banglish")
        self.assertEqual(trace.query_summary()["interpretation"], "model")
        self.assertEqual(self.model.generate.call_args.args[2], [])

    def test_translated_lookup_overrides_false_write_trigger(self):
        question = "Amar Task TASK-123 cancel hoise?"
        self.model.generate.return_value = interpreted("banglish", "lookup", "Has my Task [[KEEP_1]] been cancelled?")
        context = ReadContext(self.client, self.ctx, schemas={"Task": {"name": "Task", "fields": []}})
        with (patch.object(orchestrator, "retrieve", return_value=context) as retrieve,
              patch.object(orchestrator, "plan_mutation") as mutate,
              patch.object(orchestrator, "run_tool_loop") as run):
            orchestrator.run_agent(question, self.ctx, llm=self.model)
        mutate.assert_not_called()
        self.assertIn("Has my Task TASK-123 been cancelled?", retrieve.call_args.args[-1])
        self.assertEqual(run.call_args.args[0], question)

    def test_translated_question_runs_a_self_service_tool_end_to_end(self):
        load_all_tools()
        question = "Kar odhine kaj kori ami?"
        self.model.generate.side_effect = [
            interpreted("banglish", "lookup", "Who is my reporting manager?"),
            LLMResponse(text="Apnar reporting manager Test Manager."),
        ]
        self.client.get_list.return_value = [{"reports_to": "EMP-002"}]
        self.client.get_doc.return_value = {"employee_name": "Test Manager"}
        with patch.object(profile, "get_frappe_client", return_value=self.client):
            result = orchestrator.run_agent(question, self.ctx, llm=self.model)
        self.assertEqual(result.answer, "Apnar reporting manager Test Manager.")
        self.assertEqual(result.tool_log[0]["tool"], "get_my_reporting_manager")
        self.client.get_list.assert_called_once_with("Employee", ["reports_to"], filters={"name": "EMP-001"}, limit=1)
        self.assertEqual(self.model.generate.call_args.args[1][0].text, question)

    def test_change_reuses_proposal_flow_with_original_values(self):
        question = 'TASK-123 এর সাবজেক্ট "QA review" করে দাও।'
        self.model.generate.return_value = interpreted("bangla", "change", "Update Task [[KEEP_1]] subject to [[KEEP_2]]")
        with patch.object(orchestrator, "plan_mutation") as plan:
            orchestrator.run_agent(question, self.ctx, llm=self.model, guided_update=True)
        self.assertEqual(plan.call_args.args[0], question)
        self.assertEqual(plan.call_args.kwargs["interpreted_question"], 'Update Task TASK-123 subject to "QA review"')
        self.assertEqual(plan.call_args.kwargs["response_language"], "bangla")
        self.assertTrue(plan.call_args.kwargs["guided_update"])

    def test_policy_and_general_question_use_their_existing_tools(self):
        for intent, question, english in (
            ("policy", "paternityr baypare niyomta bujhiya diben", "What is the company's paternity leave policy?"),
            ("conversation", "পাইথনের লিস্ট কিভাবে সাজাতে হয়?", "How do I sort a Python list?"),
        ):
            with self.subTest(intent=intent), patch.object(orchestrator, "run_tool_loop") as run:
                self.model.generate.return_value = interpreted("banglish", intent, english)
                orchestrator.run_agent(question, self.ctx, llm=self.model)
                tools = run.call_args.kwargs["allowed_tools"]
                self.assertEqual("search_hr_policy" in tools, intent == "policy")
                self.assertNotIn("query_records", tools)
                self.assertIn(english, run.call_args.kwargs["guidance"])

    def test_preserves_literals_and_rejects_added_ids_or_tool_calls(self):
        original = '"QA Alpha" EMP-001 এর [[MASK_1]] তথ্য ২০২৬-১২-০৭ তারিখে দেখাও।'
        english = "Show [[KEEP_1]] [[KEEP_2]] [[KEEP_3]] details on [[KEEP_4]]."
        self.model.generate.return_value = interpreted("bangla", "lookup", english)
        result = interpret_question(original, self.model)
        self.assertEqual(result.english, 'Show "QA Alpha" EMP-001 [[MASK_1]] details on ২০২৬-১২-০৭.')
        sent = self.model.generate.call_args.args[1][0].text
        for protected in ("QA Alpha", "EMP-001", "MASK_1", "২০২৬-১২-০৭"):
            self.assertNotIn(protected, sent)
        for translated in (english + " EMP-002", english.replace("[[KEEP_4]]", "today"), english + " [[KEEP_8]]"):
            self.model.generate.return_value = interpreted("bangla", "lookup", translated)
            self.assertIsNone(interpret_question(original, self.model))
        self.model.generate.return_value = LLMResponse(tool_calls=[ToolCall("propose_mutation", {})])
        self.assertIsNone(interpret_question(original, self.model))

    def test_follows_mixed_language_topic_and_does_not_send_images_to_interpreter(self):
        self.model.generate.side_effect = [
            interpreted("banglish", "lookup", "What about last month?"),
            interpreted("bangla", "lookup", "Show recent Purchase Orders."),
        ]
        with (patch.object(orchestrator, "retrieve", return_value=ReadContext(self.client, self.ctx)) as retrieve,
              patch.object(orchestrator, "run_tool_loop") as run):
            image = ImageData("image/png", b"fixture")
            orchestrator.run_agent("agerr maash ta?", self.ctx, llm=self.model, images=[image],
                                   history=[Message("user", "সাম্প্রতিক ক্রয় আদেশ দেখাও")])
        self.assertIn("Show recent Purchase Orders.", retrieve.call_args.args[-1])
        self.assertIn("dates_for_current_request", run.call_args.kwargs["guidance"])
        self.assertEqual(run.call_args.kwargs["images"], [image])
        self.assertFalse(any(message.images for call in self.model.generate.call_args_list for message in call.args[1]))

    def test_unavailable_interpreter_does_not_turn_keywords_into_a_write(self):
        self.model.generate.side_effect = LLMError("unavailable")
        with (patch.object(orchestrator, "retrieve", return_value=ReadContext(self.client, self.ctx)),
              patch.object(orchestrator, "plan_mutation") as mutate,
              patch.object(orchestrator, "run_tool_loop") as run):
            orchestrator.run_agent("Amar task cancel hoise?", self.ctx, llm=self.model)
        mutate.assert_not_called()
        run.assert_called_once()

    def test_frappe_read_retry_accepts_the_client_error_shape(self):
        retry = ReadRetry({"Task": {"fields": [{"fieldname": "due_date", "label": "Due Date"}]}}, {})
        call = ToolCall("query_records", {"doctype": "Task"})
        issue = FrappeError(417, "Frappe request failed", error_type="ValidationError",
                            error_message="Invalid field: due_date")
        result = {"error": "Validation failed"}
        self.assertIsNone(retry.handle_failure(call, ToolExecution("invalid", issue), result))
        self.assertEqual(result["correction"]["validation_message"], "Invalid field: due_date")
