import hashlib
import asyncio
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from integration_server import FixtureEmbeddings, fixture_app, fixture_pdf
from langchain_core.documents import Document

from app.services.vector_store import VectorStoreService


class SecurityFixes(unittest.TestCase):
    def test_stale_corpus_cannot_answer_through_either_endpoint(self):
        from contextlib import ExitStack

        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            client = stack.enter_context(TestClient(fixture_app(stack, Path(directory))))
            headers = {"X-Chat-Session-Id": str(uuid4())}
            original = client.post("/upload", headers=headers, files={"files": ("original.pdf", fixture_pdf(), "application/pdf")})
            replacement = client.post("/upload", headers=headers, files={"files": ("replacement.pdf", fixture_pdf(), "application/pdf")})
            self.assertEqual(original.status_code, 200, original.text)
            self.assertEqual(replacement.status_code, 200, replacement.text)
            self.assertNotEqual(original.json()["corpus_id"], replacement.json()["corpus_id"])
            question = {"question": "What is the notice period?", "corpus_id": original.json()["corpus_id"]}
            for endpoint in ("/ask", "/ask/stream"):
                self.assertEqual(client.post(endpoint, headers=headers, json=question).status_code, 409)
            question["corpus_id"] = replacement.json()["corpus_id"]
            self.assertEqual(client.post("/ask", headers=headers, json=question).status_code, 200)

    def test_upload_backpressure_preserves_http_status(self):
        from contextlib import ExitStack

        from fastapi import HTTPException
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            client = stack.enter_context(TestClient(fixture_app(stack, Path(directory))))
            with patch("app.routes.upload.run_bounded_worker", side_effect=HTTPException(429, "Workers busy")):
                result = client.post(
                    "/upload", headers={"X-Chat-Session-Id": str(uuid4())},
                    files={"files": ("policy.pdf", fixture_pdf(), "application/pdf")},
                )
            self.assertEqual(result.status_code, 429)
            self.assertEqual(result.json()["detail"], "Workers busy")

    def test_gateway_binds_document_access_to_the_authenticated_account(self):
        from contextlib import ExitStack

        from fastapi.testclient import TestClient
        from pydantic import SecretStr

        from app.config import get_settings

        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            app = fixture_app(stack, Path(directory))
            secret = "fixture-gateway-secret-for-integration"
            stack.enter_context(patch.object(get_settings(), "workspace_gateway_secret", SecretStr(secret)))
            client = stack.enter_context(TestClient(app))
            browser = {"X-Chat-Session-Id": str(uuid4())}

            def headers(user):
                return {**browser, "X-DocumentRAG-User": user, "X-DocumentRAG-Gateway-Secret": secret}

            self.assertEqual(client.get("/status", headers=browser).status_code, 401)
            self.assertEqual(client.get("/status", headers={**browser, "X-DocumentRAG-User": "first"}).status_code, 401)
            first = headers("first")
            second = headers("second")
            upload = client.post("/upload", headers=first, files={"files": ("policy.pdf", fixture_pdf(), "application/pdf")})
            self.assertEqual(upload.status_code, 200, upload.text)
            self.assertFalse(upload.json()["browser_history_allowed"])
            self.assertTrue(client.get("/status", headers=first).json()["pdf_loaded"])
            self.assertFalse(client.get("/status", headers=second).json()["pdf_loaded"])
            self.assertEqual(client.delete("/session", headers=second).status_code, 200)
            self.assertTrue(client.get("/status", headers=first).json()["pdf_loaded"])

    def test_chat_applies_the_same_moderation_gate_to_json_and_streaming(self):
        from contextlib import ExitStack

        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            client = stack.enter_context(TestClient(fixture_app(stack, Path(directory))))
            headers = {"X-Chat-Session-Id": str(uuid4())}
            upload = client.post("/upload", headers=headers, files={"files": ("policy.pdf", fixture_pdf(), "application/pdf")})
            self.assertEqual(upload.status_code, 200, upload.text)
            question = {"question": "What is the notice period?"}
            with patch("app.routes.chat.content_allowed", side_effect=[True, False, True, False]) as check:
                response = client.post("/ask", headers=headers, json=question)
                self.assertEqual(response.status_code, 200)
                self.assertIsNone(response.json()["sources"])
                self.assertEqual(response.json()["model_used"], "none")
                stream = client.post("/ask/stream", headers=headers, json=question)
                self.assertIn("event: done", stream.text)
                self.assertNotIn("12 days", stream.text)
                self.assertNotIn("event: token", stream.text)
                self.assertEqual([call.args[1] for call in check.call_args_list], ["question", "answer"] * 2)

    def test_moderation_rejects_invalid_decisions(self):
        from fastapi import HTTPException
        from httpx import AsyncClient, MockTransport, Response
        from pydantic import HttpUrl

        from app.config import get_settings
        from app.services.moderation import content_allowed

        transport = MockTransport(lambda request: Response(200, json={"allowed": "true"}))
        with (
            patch.object(get_settings(), "moderation_url", HttpUrl("http://127.0.0.1:9090/check")),
            patch("app.services.moderation.httpx.AsyncClient", return_value=AsyncClient(transport=transport)),
            self.assertRaises(HTTPException) as unavailable,
        ):
            asyncio.run(content_allowed("What is the notice period?", "question"))
        self.assertEqual(unavailable.exception.status_code, 503)

    def test_gradio_transport_bounds_both_uploads_and_chat_payloads(self):
        from fastapi import FastAPI, Request
        from fastapi.testclient import TestClient
        from app.config import get_settings
        from app.services.body_limits import BodyLimitMiddleware
        app = FastAPI()
        app.add_middleware(BodyLimitMiddleware)
        @app.post("/gradio_api/upload")
        async def upload(request: Request):
            return {"bytes": len(await request.body())}
        with TestClient(app) as client:
            self.assertEqual(client.post("/gradio_api/upload", content=b"x" * 140_000).status_code, 200)
            self.assertEqual(client.post("/gradio_api/call/ask", content=b"x" * 140_000).status_code, 413)
            self.assertEqual(client.post("/gradio_api/upload", headers={
                "content-length": str(get_settings().max_file_size + 1_048_577)
            }).status_code, 413)

    def test_large_shared_parents_round_trip_without_duplication(self):
        parent = "alpha beta gamma delta " * 8000
        docs = [Document(page_content=f"passage {i}", metadata={
            "parent_content": parent, "parent_id": "section", "source_file": "policy.pdf",
        }) for i in range(167)]
        with tempfile.TemporaryDirectory() as directory, patch.object(
            VectorStoreService, "sessions_directory", return_value=directory
        ), patch("app.services.vector_store.get_local_embeddings", return_value=FixtureEmbeddings()):
            service = VectorStoreService(str(uuid4()))
            service.create_from_documents(docs)
            manifest = Path(service._persist_path()) / "metadata.json"
            self.assertLess(manifest.stat().st_size, 300_000)
            self.assertEqual(len(json.loads(manifest.read_text())["parents"]), 1)
            expected = hashlib.sha256(json.dumps(
                [(d.metadata, d.page_content) for d in docs], sort_keys=True, default=str
            ).encode()).hexdigest()
            self.assertEqual(service.corpus_id, expected)
            restored = VectorStoreService(service.session_id)
            self.assertTrue(restored.is_ready)
            self.assertEqual(restored.corpus_id, expected)
            self.assertEqual(restored.similarity_search("passage")[0].metadata["parent_content"], parent)

    def test_oversized_replacement_does_not_overwrite_previous_corpus(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            VectorStoreService, "sessions_directory", return_value=directory
        ), patch("app.services.vector_store.get_local_embeddings", return_value=FixtureEmbeddings()):
            service = VectorStoreService(str(uuid4()))
            service.create_from_documents([Document(page_content="Original passage")])
            corpus = service.corpus_id
            with patch("app.services.vector_store._MAX_MANIFEST_BYTES", 300):
                with self.assertRaisesRegex(ValueError, "storage limit"):
                    service.create_from_documents([Document(page_content="x" * 1000)])
            self.assertEqual(service.corpus_id, corpus)
            self.assertEqual(VectorStoreService(service.session_id).corpus_id, corpus)

    def test_manifest_commit_failure_leaves_previous_index_restartable(self):
        from os import replace

        with tempfile.TemporaryDirectory() as directory, patch.object(
            VectorStoreService, "sessions_directory", return_value=directory
        ), patch("app.services.vector_store.get_local_embeddings", return_value=FixtureEmbeddings()):
            service = VectorStoreService(str(uuid4()))
            service.create_from_documents([Document(page_content="Original passage")])
            corpus = service.corpus_id

            def replace_file(source, destination):
                if destination.name == "metadata.json":
                    raise OSError("Simulated manifest write failure")
                replace(source, destination)

            with patch("app.services.vector_store.os.replace", side_effect=replace_file):
                with self.assertRaises(OSError):
                    service.create_from_documents([Document(page_content="New passage"), Document(page_content="Another passage")])
            self.assertEqual(service.corpus_id, corpus)
            self.assertEqual(VectorStoreService(service.session_id).corpus_id, corpus)
            self.assertEqual(len(list(Path(service._persist_path()).glob("*.faiss"))), 1)

    def test_legacy_json_indexes_still_restore(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            VectorStoreService, "sessions_directory", return_value=directory
        ), patch("app.services.vector_store.get_local_embeddings", return_value=FixtureEmbeddings()):
            service = VectorStoreService(str(uuid4()))
            service.create_from_documents([Document(page_content="Original passage", metadata={"parent_content": "Full parent"})])
            corpus = service.corpus_id
            manifest = Path(service._persist_path()) / "metadata.json"
            data = json.loads(manifest.read_text())
            for value in data["documents"].values():
                value["metadata"]["parent_content"] = data["parents"][value.pop("parent_ref")]
            data.pop("parents")
            (manifest.parent / f"index-{data['index_sha256']}.faiss").rename(manifest.parent / "index.faiss")
            data["schema_version"] = 1
            manifest.write_text(json.dumps(data))
            self.assertEqual(VectorStoreService(service.session_id).corpus_id, corpus)


@unittest.skipUnless(importlib.util.find_spec("gradio"), "Requires the Gradio installation profile")
class GradioSecurityFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
        import gradio_app
        cls.gradio = gradio_app

    def test_state_factory_assigns_distinct_valid_capabilities(self):
        import gradio as gr
        from app.services.session_vector_registry import is_valid_session_id
        state = next(block for block in self.gradio.demo.blocks.values() if isinstance(block, gr.State))
        from gradio.state_holder import SessionState
        first_session, second_session = SessionState(self.gradio.demo), SessionState(self.gradio.demo)
        first, second = first_session[state._id], second_session[state._id]
        self.assertEqual(first_session[state._id], first)
        self.assertNotEqual(first, second)
        self.assertTrue(is_valid_session_id(first))
        self.assertTrue(is_valid_session_id(second))

    def test_gradio_uses_bounded_ingestion_and_isolated_chat_services(self):
        from contextlib import ExitStack
        from app.services.session_vector_registry import SessionVectorRegistry
        from app.routes.chat import get_llm_service
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            fixture_app(stack, Path(directory))
            registry = SessionVectorRegistry(4)
            stack.enter_context(patch("app.routes.upload._vector_registry", registry))
            pdf = Path(directory) / "policy.pdf"
            pdf.write_bytes(fixture_pdf())
            first, second = str(uuid4()), str(uuid4())
            result = asyncio.run(self.gradio.upload_pdf_files([str(pdf)], first))
            self.assertEqual(result[2]["status"], "success", result)
            self.assertIn(first, registry._stores)
            self.assertFalse(registry.get_or_create(second).is_ready)
            self.assertIsNot(get_llm_service(registry.get_or_create(first)),
                             get_llm_service(registry.get_or_create(second)))
            async def ask(question):
                return [item async for item in self.gradio.stream_chat_response(
                    question, None, "Strict to Source", True, [], first)]
            oversized = asyncio.run(ask("x" * 2001))
            self.assertIn("2000", oversized[-1][1])
            service = registry.get_or_create(first)
            service.operation_lock.acquire()
            try:
                busy = asyncio.run(ask("Notice period?"))
                self.assertIn("already in progress", busy[-1][1])
            finally:
                service.operation_lock.release()
            events = asyncio.run(ask("Notice period?"))
            self.assertEqual(events[-1][1], "Answer complete")
            self.assertIn("12 days", events[-1][0][-1]["content"])
            import gradio as gr
            chatbot = next(block for block in self.gradio.demo.blocks.values() if isinstance(block, gr.Chatbot))
            chatbot.postprocess(events[-1][0])
            self.assertTrue(get_llm_service(service)._history)
            self.assertEqual(self.gradio.clear_chat(events[-1][0], first)[0], [])
            self.assertFalse(get_llm_service(service)._history)
            replacement, _, _, cleared, message = self.gradio.delete_documents(first)
            self.assertNotEqual(first, replacement)
            self.assertEqual(cleared, [])
            self.assertIn("cleared", message)
            self.assertFalse(registry.get_or_create(replacement).is_ready)

    def test_gradio_enforces_client_rate_limit_and_shared_capacity(self):
        from threading import BoundedSemaphore
        import gradio as gr
        from fastapi import HTTPException, Request
        from app.config import get_settings
        from app.services.ip_rate_limit import check_upload_rate_limit
        request = gr.Request(Request({"type": "http", "headers": [], "client": ("203.0.113.7", 1)}))
        with patch.object(get_settings(), "rate_limit_upload_per_minute", 1), patch(
            "app.services.ip_rate_limit._upload_hits", {}
        ):
            with self.gradio.gradio_operation(request, check_upload_rate_limit):
                pass
            with self.assertRaises(HTTPException) as limited:
                with self.gradio.gradio_operation(request, check_upload_rate_limit):
                    pass
            self.assertEqual(limited.exception.status_code, 429)
        slots = BoundedSemaphore(1)
        slots.acquire()
        with patch("app.services.request_limits._slots", return_value=slots):
            with self.assertRaises(HTTPException) as busy:
                with self.gradio.gradio_operation(request, lambda request: None):
                    pass
            self.assertEqual(busy.exception.status_code, 429)
