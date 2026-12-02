import asyncio
import json
import threading
import time
import unittest
from unittest.mock import patch

from langchain_core.documents import Document

from app.services.llm_service import VERIFICATION_PENDING, LLMService


class VerificationQueueTests(unittest.TestCase):
    def setUp(self):
        self.service = LLMService()
        pause = patch.object(self.service, "_verification_pause")
        self.pause = pause.start()
        self.addCleanup(pause.stop)
        self.docs = [Document(page_content="The coordinator records incoming alerts. Staff must notify the manager before deleting records.",
                              metadata={"source_file": "procedure.pdf"})]
        self.draft = "Alerts are logged by the coordinator [E1].\n\nStaff must inform the manager before records are deleted [E1]."

    def response(self, ids):
        return json.dumps({"verdicts": [{"id": number, "verdict": "supported", "quotes": [{"evidence_id": "E1",
            "text": "The coordinator records incoming alerts." if number == 1 else "Staff must notify the manager before deleting records."}]} for number in ids]})

    def test_remaining_claims_continue_after_batch_group_boundary(self):
        warnings, updates = [], []
        with patch.object(self.service.settings, "grounding_batch_claims", 1), patch.object(self.service.settings, "grounding_max_batches", 1), \
             patch.object(self.service, "generate_text", side_effect=[(self.response([1]), "fixture", []), (self.response([2]), "fixture", [])]) as generate:
            result = self.service._semantic_check(self.draft, self.docs, False, "fixture", time.monotonic()+5, warnings,
                                                  lambda message, preview: updates.append((message, preview)))
        self.assertIn("Alerts are logged", result)
        self.assertIn("Staff must inform", result)
        self.assertFalse(warnings)
        self.assertEqual(generate.call_count, 2)
        self.assertTrue(any("next verification batch group" in message for message, _ in updates))
        self.assertTrue(any(preview and "procedure.pdf" in preview for _, preview in updates))

    def test_verification_call_budget_preserves_checkpoint_for_retry(self):
        with (
            patch.object(self.service.settings, "grounding_batch_claims", 1),
            patch.object(self.service.settings, "grounding_max_verification_calls", 1),
            patch.object(self.service, "generate_text", side_effect=[
                (self.response([1]), "fixture", []), (self.response([2]), "fixture", []),
            ]) as generate,
        ):
            warnings = []
            result = self.service._semantic_check(
                self.draft, self.docs, False, "fixture", time.monotonic() + 5,
                warnings, recovery_question="Summarize the procedure",
            )
            self.assertEqual(generate.call_count, 1)
            self.assertIn("Alerts are logged", result)
            self.assertNotIn("Staff must inform", result)
            self.assertIn(VERIFICATION_PENDING, warnings)
            warnings = []
            result = self.service._semantic_check(
                self.draft, self.docs, False, "fixture", time.monotonic() + 5,
                warnings, recovery_question="Summarize the procedure",
            )
            self.assertEqual(generate.call_count, 2)
            self.assertEqual(result, self.draft)
            self.assertFalse(warnings)

    def test_transient_failure_retries_remaining_batch_and_returns_complete(self):
        warnings, calls = [], []
        def generate(system, question, evidence, *args, **kwargs):
            ids = [claim["id"] for claim in json.loads(evidence)["claims"]]
            calls.append(ids)
            if len(calls) == 1:
                raise ConnectionError("temporary outage")
            return self.response(ids), "fixture", []
        with patch.object(self.service, "generate_text", side_effect=generate):
            result = self.service._semantic_check(self.draft, self.docs, False, "fixture", time.monotonic()+5, warnings)
        self.assertEqual(calls, [[1,2], [1], [2]])
        self.assertEqual(result, self.draft)
        self.assertFalse(warnings)

    def test_partial_json_keeps_confirmed_claim_and_retries_only_missing_id(self):
        requests = []
        def generate(system, question, evidence, *args, **kwargs):
            ids = [claim["id"] for claim in json.loads(evidence)["claims"]]
            requests.append(ids)
            return self.response([ids[0]]), "fixture", []
        warnings = []
        with patch.object(self.service, "generate_text", side_effect=generate):
            result = self.service._semantic_check(self.draft, self.docs, False, "fixture", time.monotonic()+5, warnings)
        self.assertEqual(requests, [[1,2], [2]])
        self.assertEqual(result, self.draft)
        self.assertFalse(warnings)

    def test_rate_limit_after_partial_success_keeps_prefix_and_honors_cooldown(self):
        from app.services import llm_service
        calls = []
        def generate(system, question, evidence, *args, **kwargs):
            ids = [claim["id"] for claim in json.loads(evidence)["claims"]]
            calls.append(ids)
            if len(calls) == 1:
                return self.response([1]), "fixture", []
            if len(calls) == 2:
                llm_service._cooldowns["fixture"] = time.monotonic() + 1
                raise RuntimeError("Provider quota temporarily unavailable")
            return self.response(ids), "fixture", []
        warnings = []
        with patch.dict(llm_service._cooldowns, {}, clear=True), patch.object(self.service, "generate_text", side_effect=generate):
            result = self.service._semantic_check(self.draft, self.docs, False, "fixture", time.monotonic()+5, warnings)
        self.assertEqual(calls, [[1,2], [2], [2]])
        self.assertEqual(result, self.draft)
        self.assertFalse(warnings)
        self.assertTrue(any(call.args[0] > 0.8 for call in self.pause.call_args_list))

    def test_truncated_output_is_rebatched_without_losing_claims(self):
        calls = []
        def generate(system, question, evidence, *args, **kwargs):
            ids = [claim["id"] for claim in json.loads(evidence)["claims"]]
            calls.append(ids)
            if len(calls) == 1:
                return '{"verdicts":[', "fixture", ["The response may be incomplete."]
            return self.response(ids), "fixture", []
        warnings = []
        with patch.object(self.service, "generate_text", side_effect=generate):
            result = self.service._semantic_check(self.draft, self.docs, False, "fixture", time.monotonic()+5, warnings)
        self.assertEqual(calls, [[1,2], [1], [2]])
        self.assertEqual(result, self.draft)
        self.assertFalse(warnings)

    def test_checkpoint_resume_does_not_repeat_confirmed_claims_or_regenerate_draft(self):
        calls = []
        key = self.service._cache_key("Explain the procedure", self.docs, "fixture", False)
        def initial(system, question, evidence, *args, **kwargs):
            ids = [claim["id"] for claim in json.loads(evidence)["claims"]]
            calls.append(ids)
            return self.response([1]), "fixture", []
        with patch.object(self.service.settings, "grounding_retry_attempts", 0), patch.object(self.service, "generate_text", side_effect=initial):
            warnings = []
            self.service._finalize_answer("Explain the procedure", self.draft, {"E1":"[procedure.pdf]"}, self.docs,
                                          False, True, "fixture", 800, time.monotonic()+5, warnings, cache_key=key)
        self.assertIn(VERIFICATION_PENDING, warnings)
        self.assertIsNotNone(self.service._pending_draft(key))
        self.service.remember_turn("Explain the procedure", "Partial answer. " + VERIFICATION_PENDING)
        self.assertEqual(self.service._history, [])
        resumed = []
        def finish(system, question, evidence, *args, **kwargs):
            self.assertEqual(args[1], "grounding_judge")
            ids = [claim["id"] for claim in json.loads(evidence)["claims"]]
            resumed.append(ids)
            return self.response(ids), "fixture", []
        with patch.object(self.service, "generate_text", side_effect=finish):
            answer, _, _, warnings = self.service.generate_answer("Explain the procedure", self.docs, "fixture")
        self.assertEqual(resumed, [[2]])
        self.assertIn("Alerts are logged", answer)
        self.assertIn("Staff must inform", answer)
        self.assertFalse(warnings)
        self.assertIsNone(self.service._pending_draft(key))

    def test_stream_emits_verification_progress_and_one_complete_answer(self):
        async def draft(*args):
            yield {"type":"complete", "answer":self.draft, "model_used":"fixture"}
        def generate(system, question, evidence, *args, **kwargs):
            ids = [claim["id"] for claim in json.loads(evidence)["claims"]]
            return self.response(ids), "fixture", []
        async def run():
            with patch.object(self.service.settings,"grounding_batch_claims",1), patch.object(self.service,"stream_text",side_effect=draft), \
                 patch.object(self.service,"generate_text",side_effect=generate):
                return [event async for event in self.service.stream_answer_with_failover("Summarize the procedure",self.docs,"fixture")]
        events = asyncio.run(run())
        self.assertTrue(any(event.get("stage") == "verify" for event in events))
        self.assertTrue(all("verified_answer" not in event for event in events))
        self.assertIn("Alerts are logged", events[-1]["answer"])
        self.assertIn("Staff must inform", events[-1]["answer"])
        self.assertEqual(sum(event["type"] == "complete" for event in events),1)
        self.assertFalse(events[-1]["warnings"])

    def test_cancelling_verification_stops_later_batches(self):
        release, stopped = threading.Event(), threading.Event()
        def finalize(*args):
            progress = args[-2]
            progress("First verification batch", None)
            release.wait(timeout=2)
            try:
                progress("This later batch must be cancelled", None)
            except asyncio.CancelledError:
                stopped.set()
                raise
            self.fail("Cancellation did not stop the worker")
        async def run():
            with patch.object(self.service, "_finalize_answer", side_effect=finalize):
                events = self.service._stream_finalization("Question", self.draft, {"E1":"[procedure.pdf]"},
                    self.docs, False, True, "fixture", 800, time.monotonic()+5, [], "key")
                first = await anext(events)
                self.assertEqual(first["message"], "First verification batch")
                await events.aclose()
                release.set()
                self.assertTrue(await asyncio.to_thread(stopped.wait, 2))
        asyncio.run(run())
