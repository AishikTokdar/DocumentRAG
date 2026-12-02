import asyncio
import json
import time
import unittest
from unittest.mock import patch

from langchain_core.documents import Document

from app.services.evidence import format_evidence
from app.services.llm_service import LLMService
from app.services.semantic_grounding import claim_plan, is_extract, supported_claims


class GroundingQualityTests(unittest.TestCase):
    def setUp(self):
        pause = patch.object(LLMService, "_verification_pause")
        pause.start()
        self.addCleanup(pause.stop)
        self.docs = [Document(page_content="The coordinator logs alerts. Staff must notify the manager before deleting records.",
                              metadata={"source_file": "policy.pdf", "page": 0})]
        self.citations = format_evidence(self.docs)[1]

    def judge(self, verdict="supported", quote="The coordinator logs alerts."):
        return json.dumps({"verdicts": [{"id": 1, "verdict": verdict,
                                         "quotes": [{"evidence_id": "E1", "text": quote}]}]})

    def test_valid_paraphrase_accepted_with_real_supporting_quote(self):
        service = LLMService()
        draft = "The coordinator records incoming alerts [E1]."
        with patch.object(service, "generate_text", side_effect=[(draft, "fixture", []), (self.judge(), "fixture", [])]) as generate:
            answer, _, _, warnings = service.generate_answer("What does the coordinator do?", self.docs)
        self.assertIn("records incoming alerts", answer)
        self.assertIn("policy.pdf", answer)
        self.assertFalse(warnings)
        self.assertEqual(generate.call_args_list[1].args[4], "grounding_judge")

    def test_unrelated_non_numeric_claim_and_swapped_roles_are_withheld(self):
        for draft in ("Every visitor must provide biometric authentication [E1].",
                      "The manager must notify staff before deleting records [E1].",
                      "Staff may delete records without notifying anyone [E1]."):
            with self.subTest(draft=draft):
                service = LLMService()
                with patch.object(service, "generate_text", return_value=(self.judge("unsupported"), "fixture", [])):
                    warnings = []
                    checked = service._semantic_check(draft, self.docs, False, "fixture", time.monotonic() + 5, warnings)
                answer = service._check_document_answer(checked, self.citations, self.docs, False, True, warnings)
                self.assertTrue(answer.startswith("I cannot"))
                self.assertTrue(warnings)

    def test_judge_cannot_grant_support_with_fabricated_quote(self):
        _, claims = claim_plan("The coordinator records incoming alerts [E1].", self.docs, False)
        for response in (self.judge(quote="Invented proof"), "not json", '{"verdicts":[]}',
                         self.judge(quote="The"),
                         self.judge().replace('"id": 1', '"id": true'),
                         self.judge().replace('"E1"', '"E2"')):
            self.assertFalse(supported_claims(response, claims, {"E1": self.docs[0].page_content}))

    def test_neutral_heading_does_not_become_a_claim_and_literal_paragraph_skips_judge(self):
        answer = "## policy.pdf\nThe coordinator logs alerts. Staff must notify the manager before deleting records [E1]."
        _, claims = claim_plan(answer, self.docs, False)
        self.assertEqual(len(claims), 1)
        self.assertNotIn("policy.pdf", claims[0].text)
        self.assertTrue(is_extract(claims[0], {"E1": self.docs[0].page_content}))

    def test_conditions_and_negations_cannot_use_the_extract_bypass(self):
        for source, claim in (("If authorized, staff may delete records.", "Staff may delete records"),
                              ("Visitors are not permitted inside.", "permitted inside")):
            _, claims = claim_plan(claim + " [E1].", [], False)
            self.assertFalse(is_extract(claims[0], {"E1": source}))

    def test_exact_extract_needs_no_second_api_request(self):
        service = LLMService()
        draft = "The coordinator logs alerts [E1]."
        docs = [Document(page_content="The coordinator logs alerts.", metadata={"source_file": "policy.pdf"})]
        with patch.object(service, "generate_text", return_value=(draft, "fixture", [])) as generate:
            answer, _, _, _ = service.generate_answer("What does the coordinator do?", docs)
        self.assertIn("logs alerts", answer)
        self.assertEqual(generate.call_count, 1)

    def test_judge_failure_keeps_extract_and_hybrid_background_without_caching(self):
        draft = ("The coordinator logs alerts [E1].\n\nBiometric checks are mandatory [E1].\n\n"
                 "## Background knowledge\n\nAccess controls can reduce risk.")
        service = LLMService()
        docs = [Document(page_content="The coordinator logs alerts.", metadata={"source_file": "policy.pdf"})]
        with patch.object(service, "generate_text", side_effect=[(draft, "fixture", []), RuntimeError("outage")]):
            answer, _, _, warnings = service.generate_answer("Explain the procedures", docs, hybrid_mode=True)
        self.assertIn("logs alerts", answer)
        self.assertIn("Access controls", answer)
        self.assertNotIn("Biometric checks", answer)
        self.assertTrue(warnings)
        self.assertFalse(service._answers)

    def test_stream_and_json_use_same_semantic_verdict(self):
        draft = "Biometric checks are mandatory [E1]."
        async def stream(*args):
            yield {"type": "token", "content": draft}
            yield {"type": "complete", "answer": draft, "model_used": "fixture"}
        async def run():
            service = LLMService()
            with patch.object(service, "stream_text", side_effect=stream), patch.object(service, "generate_text", return_value=(self.judge("unsupported"), "fixture", [])):
                return [event async for event in service.stream_answer_with_failover("What are the rules?", self.docs)]
        final = asyncio.run(run())[-1]
        self.assertTrue(final["answer"].startswith("I cannot"))
        self.assertTrue(final["warnings"])

    def test_deadline_and_oversized_claim_fail_closed_without_api(self):
        for deadline, budget in ((time.monotonic() - 1, 6500), (time.monotonic() + 5, 512)):
            service = LLMService()
            with patch.object(service.settings, "grounding_input_tokens", budget), patch.object(service, "generate_text") as generate:
                checked = service._semantic_check("Unverified claim " * 700 + "[E1].", self.docs, False, "fixture", deadline, [])
            self.assertNotIn("Unverified claim", checked)
            generate.assert_not_called()

    def test_batch_group_continues_until_each_claim_has_a_verdict(self):
        service = LLMService()
        draft = "The coordinator records incoming alerts [E1].\n\nThe manager controls record deletion [E1]."
        warnings = []
        with patch.object(service.settings, "grounding_batch_claims", 1), patch.object(service.settings, "grounding_max_batches", 1), \
                patch.object(service, "generate_text", side_effect=[(self.judge(), "fixture", []),
                    ('{"verdicts":[{"id":2,"verdict":"unsupported","quotes":[]}]}', "fixture", [])]) as generate:
            answer = service._semantic_check(draft, self.docs, False, "fixture", time.monotonic() + 5, warnings)
        self.assertIn("records incoming alerts", answer)
        self.assertNotIn("controls record deletion", answer)
        self.assertFalse(any("incomplete" in warning for warning in warnings))
        self.assertEqual(generate.call_count, 2)

    def test_bad_clause_does_not_discard_a_verified_clause_in_the_same_paragraph(self):
        service = LLMService()
        draft = "The coordinator logs alerts [E1]. Visitors require biometric screening [E1]."
        verdict = json.dumps({"verdicts": [{"id": 2, "verdict": "unsupported", "quotes": []}]})
        docs = [Document(page_content="The coordinator logs alerts.", metadata={"source_file": "policy.pdf"})]
        with patch.object(service, "generate_text", side_effect=[(draft, "fixture", []), (verdict, "fixture", [])]):
            answer, _, _, warnings = service.generate_answer("Summarize the procedure", docs)
        self.assertIn("logs alerts", answer)
        self.assertNotIn("Visitors require", answer)
        self.assertTrue(warnings)

    def test_local_report_filter_keeps_supported_clauses_in_one_paragraph(self):
        from app.services.evidence import ground_answer
        draft = "The retention period is 12 months [E1]. The retention period is 99 months [E1]."
        docs = [Document(page_content="The retention period is 12 months.")]
        result = ground_answer(draft, {"E1": "[policy]"}, docs, preserve_valid_blocks=True)
        self.assertIn("12 months", result)
        self.assertNotIn("99 months", result)

    def test_literal_sentence_with_a_neighboring_condition_requires_semantic_review(self):
        _, claims = claim_plan("Staff may delete records [E1].", [], False)
        self.assertFalse(is_extract(claims[0], {"E1": "Only after manager approval. Staff may delete records."}))
