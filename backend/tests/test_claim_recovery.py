import asyncio
import json
import time
import unittest
from unittest.mock import Mock, patch

from langchain_core.documents import Document

from app.agents.assembler import AssemblerAgent
from app.services.claim_recovery import REVIEW_PROMPT, parse_repairs, scoped_refs
from app.services.evidence import OMITTED_PASSAGE, format_evidence, token_count
from app.services.llm_service import VERIFICATION_PENDING, LLMService
from app.services.semantic_grounding import claim_plan, filter_claims, supported_claims
from app.services.vector_store import VectorStoreService


class ClaimRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.service = LLMService()
        pause = patch.object(self.service, "_verification_pause")
        pause.start()
        self.addCleanup(pause.stop)
        self.docs = [Document(page_content="The notice period is 12 days. Staff retain logs.",
                              metadata={"source_file": "policy.pdf", "document_id": "policy", "page": 0})]
        self.draft = "The notice period is 99 days [E1]. Staff retain logs [E1]."

    def verdict(self, key=1, ref="E1", quote="The notice period is 12 days.", scope=True, verdict="supported"):
        return json.dumps({"verdicts": [{"id": key, "verdict": verdict, "scope_preserved": scope,
                                        "quotes": [{"evidence_id": ref, "text": quote}]}]})

    def check(self, draft=None, docs=None, hybrid=False, question="Summarize the policy"):
        warnings = []
        result = self.service._semantic_check(draft or self.draft, docs if docs is not None else self.docs,
                                             hybrid, "fixture", time.monotonic() + 5, warnings,
                                             recovery_question=question)
        return result, warnings

    def test_wrong_value_is_repaired_and_valid_neighbor_remains_in_both_modes(self):
        for hybrid in (False, True):
            with self.subTest(hybrid=hybrid), patch.object(self.service, "generate_text", side_effect=[
                ('{"repairs":[{"id":1,"replacement":"The notice period is 12 days [E1]."}]}', "fixture", []),
                (self.verdict(), "fixture", []),
            ]) as generate:
                result, warnings = self.check(hybrid=hybrid)
            self.assertIn("12 days", result)
            self.assertNotIn("99 days", result)
            self.assertIn("Staff retain logs", result)
            self.assertFalse(warnings)
            self.assertEqual(generate.call_count, 2)
            self.assertEqual([claim["id"] for claim in json.loads(generate.call_args_list[0].args[2])["claims"]], [1])

    def test_true_fact_with_different_scope_is_not_accepted(self):
        with patch.object(self.service, "generate_text", side_effect=[
            ('{"repairs":[{"id":1,"replacement":"Staff retain logs [E1]."}]}', "fixture", []),
            (self.verdict(quote="Staff retain logs.", scope=False), "fixture", []),
        ]):
            result, warnings = self.check()
        self.assertEqual(result.count("Staff retain logs"), 1)
        self.assertIn(OMITTED_PASSAGE, result)
        self.assertTrue(warnings)
        self.assertNotIn(VERIFICATION_PENDING, warnings)

    def test_agreement_without_real_quote_or_scope_is_insufficient(self):
        _, claims = claim_plan("The notice period is 12 days [E1].", self.docs, False)
        sources = {"E1": self.docs[0].page_content}
        for response in (self.verdict(quote="The notice period is 15 days."),
                         self.verdict().replace(', "scope_preserved": true', ''),
                         self.verdict(scope="true")):
            self.assertFalse(supported_claims(response, claims, sources, require_scope=True))

    def test_new_evidence_reaches_json_answer_and_source_details(self):
        docs = [Document(page_content="Staff retain logs.", metadata=dict(self.docs[0].metadata))]
        recovered = Document(page_content="The notice period is 12 days.",
                             metadata={**self.docs[0].metadata, "page": 3})
        retrieve = Mock(return_value=[recovered])
        self.service.evidence_retriever = retrieve
        draft = "The notice period is 99 days [E1]."
        def generate(system, question, evidence, model, feature, *args, **kwargs):
            if feature in ("pdf_chat", "pdf_chat_repair"):
                return draft, "fixture", []
            if system == REVIEW_PROMPT:
                return self.verdict(ref="E2"), "fixture", []
            return '{"repairs":[{"id":1,"replacement":"The notice period is 12 days [E2]."}]}', "fixture", []
        with patch.object(self.service, "generate_text", side_effect=generate):
            answer, _, _, warnings = self.service.generate_answer("What is the notice period?", docs, "fixture")
        self.assertIn("12 days", answer)
        self.assertFalse(warnings)
        self.assertEqual(len(docs), 2)
        self.assertEqual(retrieve.call_args.args[1], frozenset({"policy"}))
        assembled = AssemblerAgent().process(answer, {"optimized_chunks": docs, "include_sources": True})
        self.assertEqual(assembled["source_details"][0]["page"], 4)
        self.assertEqual(assembled["source_details"][0]["source_file"], "policy.pdf")
        fresh_docs = [docs[0]]
        with patch.object(self.service, "generate_text") as generate:
            cached, _, _, warnings = self.service.generate_answer("What is the notice period?", fresh_docs, "fixture")
        self.assertEqual(cached, answer)
        self.assertEqual(len(fresh_docs), 2)
        self.assertFalse(warnings)
        generate.assert_not_called()  # Cached recovery retains its evidence, not just the answer text.

    def test_retrieval_cannot_import_another_document_even_if_callback_does(self):
        self.service.evidence_retriever = Mock(return_value=[Document(page_content="The notice period is 99 days.",
            metadata={"source_file": "other.pdf", "document_id": "other"})])
        with patch.object(self.service, "generate_text", return_value=('{"repairs":[{"id":1,"replacement":null}]}', "fixture", [])):
            result, warnings = self.check()
        self.assertEqual(len(self.docs), 1)
        self.assertNotIn("99 days", result)
        self.assertTrue(warnings)

    def test_false_rejection_gets_reviewed_again_with_broader_evidence(self):
        draft = "Staff keep logs [E1]."
        with patch.object(self.service, "generate_text", side_effect=[
            (self.verdict(verdict="unsupported"), "fixture", []),
            ('{"repairs":[{"id":1,"replacement":"Staff keep logs [E1]."}]}', "fixture", []),
            (self.verdict(quote="Staff retain logs."), "fixture", []),
        ]):
            result, warnings = self.check(draft)
        self.assertEqual(result, draft)
        self.assertFalse(warnings)

    def test_unrelated_claim_without_supported_correction_is_removed(self):
        with patch.object(self.service, "generate_text", side_effect=[
            (self.verdict(verdict="unsupported"), "fixture", []),
            ('{"repairs":[{"id":1,"replacement":null}]}', "fixture", []),
        ]):
            result, warnings = self.check("All staff require biometric scans [E1].")
        self.assertIn(OMITTED_PASSAGE, result)
        self.assertNotIn(VERIFICATION_PENDING, warnings)

    def test_interrupted_review_resumes_candidate_without_repeating_proposal_or_retrieval(self):
        retrieve = Mock(return_value=[])
        self.service.evidence_retriever = retrieve
        with patch.object(self.service.settings, "grounding_retry_attempts", 0), \
             patch.object(self.service, "generate_text", side_effect=[
                ('{"repairs":[{"id":1,"replacement":"The notice period is 12 days [E1]."}]}', "fixture", []),
                ConnectionError("temporary outage"),
             ]):
            _, warnings = self.check()
        self.assertIn(VERIFICATION_PENDING, warnings)
        with patch.object(self.service, "generate_text", return_value=(self.verdict(), "fixture", [])) as generate:
            result, warnings = self.check()
        self.assertFalse(warnings)
        self.assertIn("12 days", result)
        self.assertIn("Staff retain logs", result)
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(generate.call_args.args[0], REVIEW_PROMPT)
        self.assertEqual(retrieve.call_count, 1)

    def test_partial_proposals_retry_only_missing_ids_and_deduplicate_passages(self):
        draft = "The notice period is 99 days [E1]. The notice period is 88 days [E1]."
        calls = []
        def generate(system, question, evidence, *args, **kwargs):
            data = json.loads(evidence)
            ids = [claim["id"] for claim in data["claims"]]
            calls.append((system, ids))
            self.assertEqual(len(data["passages"]), 1)
            if system == REVIEW_PROMPT:
                return self.verdict(ids[0]), "fixture", []
            key = ids[0]
            return json.dumps({"repairs": [{"id": key, "replacement": "The notice period is 12 days [E1]."}]}), "fixture", []
        with patch.object(self.service, "generate_text", side_effect=generate):
            result, warnings = self.check(draft)
        self.assertFalse(warnings)
        self.assertEqual(result.count("12 days"), 2)
        self.assertEqual([ids for system, ids in calls if system != REVIEW_PROMPT], [[1, 2], [2]])

    def test_resume_restores_recovered_evidence_ids_without_searching_again(self):
        initial = Document(page_content="Staff retain logs.", metadata=dict(self.docs[0].metadata))
        extra = Document(page_content="The notice period is 12 days.", metadata={**initial.metadata, "page": 2})
        retrieve = Mock(return_value=[extra])
        self.service.evidence_retriever = retrieve
        draft = "The notice period is 99 days [E1]."
        with patch.object(self.service.settings, "grounding_retry_attempts", 0), patch.object(self.service, "generate_text", side_effect=[
            ('{"repairs":[{"id":1,"replacement":"The notice period is 12 days [E2]."}]}', "fixture", []),
            ConnectionError("interruption"),
        ]):
            _, warnings = self.check(draft, [initial])
        self.assertIn(VERIFICATION_PENDING, warnings)
        resumed_docs = [initial]
        with patch.object(self.service, "generate_text", return_value=(self.verdict(ref="E2"), "fixture", [])) as generate:
            result, warnings = self.check(draft, resumed_docs)
        self.assertIn("12 days [E2]", result)
        self.assertEqual(len(resumed_docs), 2)
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(retrieve.call_count, 1)
        self.assertFalse(warnings)

    def test_stream_only_publishes_replacement_after_verification(self):
        async def stream(*args):
            yield {"type": "complete", "answer": self.draft, "model_used": "fixture"}
        for hybrid in (False, True):
            async def run(hybrid=hybrid):
                service = LLMService()
                def generate(system, question, evidence, model, feature, *args, **kwargs):
                    if feature == "pdf_chat_repair":
                        return self.draft, "fixture", []
                    if system == REVIEW_PROMPT:
                        return self.verdict(), "fixture", []
                    return '{"repairs":[{"id":1,"replacement":"The notice period is 12 days [E1]."}]}', "fixture", []
                with patch.object(service, "stream_text", side_effect=stream), patch.object(service, "generate_text", side_effect=generate):
                    return [event async for event in service.stream_answer_with_failover("Summarize the policy", list(self.docs), "fixture", hybrid)]
            events = asyncio.run(run())
            self.assertIn("12 days", events[-1]["answer"])
            self.assertNotIn("99 days", events[-1]["answer"])
            self.assertFalse(events[-1]["warnings"])
            self.assertTrue(all("verified_answer" not in event for event in events))

    def test_recovery_requests_respect_input_budget(self):
        with patch.object(self.service.settings, "grounding_input_tokens", 512), \
             patch.object(self.service, "generate_text") as generate:
            _, warnings = self.check(question="question " * 900)
        generate.assert_not_called()
        self.assertIn(VERIFICATION_PENDING, warnings)

    def test_structural_edits_preserve_list_and_valid_neighbor(self):
        draft = "- The notice period is 99 days [E1]. Staff retain logs [E1]."
        blocks, claims = claim_plan(draft, self.docs, False)
        result = filter_claims(blocks, claims, {1, 2}, {1: "The notice period is 12 days [E1]."})
        self.assertTrue(result.startswith("- The notice period is 12 days"))
        self.assertIn("Staff retain logs", result)

    def test_malformed_repair_schema_cannot_modify_answer(self):
        _, claims = claim_plan(self.draft, self.docs, False)
        for response in ('{"repairs":[{"id":true,"replacement":null}]}',
                         '{"repairs":[{"id":99,"replacement":"x"}]}',
                         '{"repairs":[{"id":1}]}',
                         '{"repairs":[{"id":1,"replacement":"x"},{"id":1,"replacement":"y"}]}', 'broken'):
            self.assertFalse(parse_repairs(response, claims))

    def test_parent_evidence_retains_conditions_and_source_scope(self):
        store = VectorStoreService("claim-recovery-fixture")
        child = Document(page_content="Staff may delete records.", metadata={"document_id": "policy",
            "source_file": "policy.pdf", "parent_id": "p1", "parent_content": "Only after manager approval. Staff may delete records."})
        foreign = Document(page_content="Unrelated", metadata={"document_id": "other"})
        with patch.object(store, "similarity_search", return_value=[child, foreign]) as search:
            recovered = store.recover_evidence("When may staff delete records?", frozenset({"policy"}))
        self.assertTrue(any("Only after manager approval" in doc.page_content for doc in recovered))
        self.assertTrue(all(doc.metadata["document_id"] == "policy" for doc in recovered))
        self.assertEqual(search.call_args.kwargs["source_ids"], frozenset({"policy"}))
        self.assertLessEqual(token_count(format_evidence(recovered)[0]), 3000)

    def test_explicit_filename_can_recover_wrong_citation_without_switching_subject(self):
        docs = [*self.docs, Document(page_content="The notice period is 45 days.",
            metadata={"source_file": "other.pdf", "document_id": "other"})]
        draft = "other.pdf has a notice period of 99 days [E1]."
        _, claims = claim_plan(draft, docs, False)
        self.assertEqual(scoped_refs(claims[0], docs), ("E2",))
        with patch.object(self.service, "generate_text", side_effect=[
            ('{"repairs":[{"id":1,"replacement":"other.pdf has a notice period of 45 days [E2]."}]}', "fixture", []),
            (self.verdict(ref="E2", quote="The notice period is 45 days."), "fixture", []),
        ]):
            result, warnings = self.check(draft, docs)
        self.assertIn("45 days [E2]", result)
        self.assertFalse(warnings)

    def test_duplicate_filename_cannot_expand_scope_to_another_upload(self):
        docs = [*self.docs, Document(page_content="The notice period is 45 days.",
            metadata={"source_file": "policy.pdf", "document_id": "different-upload"})]
        _, claims = claim_plan("policy.pdf requires 99 days [E1].", docs, False)
        self.assertEqual(scoped_refs(claims[0], docs), ("E1",))

    def test_bad_proposed_value_is_retried_instead_of_declaring_no_answer(self):
        with patch.object(self.service, "generate_text", side_effect=[
            ('{"repairs":[{"id":1,"replacement":"The notice period is 88 days [E1]."}]}', "fixture", []),
            ('{"repairs":[{"id":1,"replacement":"The notice period is 12 days [E1]."}]}', "fixture", []),
            (self.verdict(), "fixture", []),
        ]):
            result, warnings = self.check()
        self.assertIn("12 days", result)
        self.assertFalse(warnings)

    def test_literal_child_with_unseen_parent_condition_requires_recovery(self):
        parent = "Only after manager approval. Staff may delete records."
        docs = [Document(page_content="Staff may delete records.", metadata={**self.docs[0].metadata,
            "parent_content": parent})]
        self.service.evidence_retriever = Mock(return_value=[Document(page_content=parent, metadata=dict(docs[0].metadata))])
        with patch.object(self.service, "generate_text", side_effect=[
            ('{"repairs":[{"id":1,"replacement":"Staff may delete records only after manager approval [E2]."}]}', "fixture", []),
            (self.verdict(ref="E2", quote=parent), "fixture", []),
        ]) as generate:
            result, warnings = self.check("Staff may delete records [E1].", docs)
        self.assertIn("only after manager approval", result)
        self.assertFalse(warnings)
        self.assertEqual(generate.call_count, 2)

    def test_review_receives_neighbor_conditions_even_when_proposal_cites_only_child(self):
        parent = "Only after manager approval. Staff may delete records."
        docs = [Document(page_content="Staff may delete records.", metadata={**self.docs[0].metadata,
            "parent_content": parent})]
        self.service.evidence_retriever = Mock(return_value=[])
        def generate(system, question, evidence, *args, **kwargs):
            data = json.loads(evidence)
            if system == REVIEW_PROMPT:
                self.assertEqual(data["claims"][0]["evidence_ids"], ["E1"])
                self.assertIn("E2", data["claims"][0]["context_evidence_ids"])
                self.assertIn("Only after manager approval", data["passages"]["E2"])
                return self.verdict(verdict="unsupported"), "fixture", []
            return '{"repairs":[{"id":1,"replacement":"Staff may delete records [E1]."}]}', "fixture", []
        with patch.object(self.service, "generate_text", side_effect=generate):
            result, warnings = self.check("Staff may delete records [E1].", docs)
        self.assertIn(OMITTED_PASSAGE, result)
        self.assertNotIn(VERIFICATION_PENDING, warnings)
