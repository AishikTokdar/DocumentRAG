"""
DocumentRAG - Pure Gradio Backend for Hugging Face Spaces

This application serves as a complete standalone Gradio backend for DocumentRAG.
It provides both an interactive, state-of-the-art web UI and exposed Gradio API endpoints
(via api_name) for document ingestion, RAG chat streaming, model choices, and system metrics.

It runs natively on Hugging Face Spaces using pure Gradio (without FastAPI).
"""

import os
os.environ["GRADIO_SSR_MODE"] = "False"

import uuid
import json
import logging
from typing import AsyncGenerator
from contextlib import ExitStack, closing, contextmanager

from fastapi import HTTPException, Request, UploadFile
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware

import gradio as gr
import gradio_client.utils as _client_utils

try:
    import spaces
except ImportError:
    class _SpacesFallback:
        @staticmethod
        def GPU(*args, **kwargs):
            if args and callable(args[0]) and len(args) == 1 and not kwargs:
                return args[0]

            def decorator(func):
                return func

            return decorator

    spaces = _SpacesFallback()

@spaces.GPU
def zerogpu_probe() -> None:
    return None

_orig_js_to_py = getattr(_client_utils, "_json_schema_to_python_type", None)

def _safe_json_schema_to_python_type(schema, defs=None):
    if isinstance(schema, bool):
        return "dict"
    if _orig_js_to_py:
        return _orig_js_to_py(schema, defs)
    return "Any"

if _orig_js_to_py:
    _client_utils._json_schema_to_python_type = _safe_json_schema_to_python_type

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["VECLIB_MAXIMUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"

from app.config import (
    MAX_PDF_FILES,
    get_settings,
    AI_PROVIDERS,
    PROVIDER_PRIORITY,
    get_embedding_fallback_chain,
    provider_has_credentials,
)
from app.models import QuestionRequest
from app.routes.upload import get_pdf_processor, get_vector_registry, upload_pdf
from app.routes.chat import _stream_pipeline, get_llm_service, require_chat_turn
from app.services.faiss_session_cleanup import maintain_session_retention, prune_stale_session_indexes
from app.services.body_limits import BodyLimitMiddleware
from app.services.ip_rate_limit import check_ask_rate_limit, check_upload_rate_limit
from app.services.request_limits import require_capacity
from app.services.session_vector_registry import is_valid_session_id
from app.services.usage_counters import read_counters
from app.services.workspace_access import gateway_user, workspace_session_id

logger = logging.getLogger(__name__)

SERVER_BOOT_ID = str(uuid.uuid4())

settings = get_settings()

def build_model_choices() -> list[str]:
    choices = [settings.default_model]
    for prov_name in PROVIDER_PRIORITY:
        provider = AI_PROVIDERS.get(prov_name)
        if provider:
            for model_id in provider.models:
                choices.append(model_id)
    return list(dict.fromkeys(choices))

ALL_MODEL_CHOICES = build_model_choices()

def ensure_session_id(session_id: str | None) -> str:
    if not isinstance(session_id, str) or not is_valid_session_id(session_id):
        return str(uuid.uuid4())
    return session_id.strip()

@contextmanager
def gradio_operation(request, rate_limit):
    http_request = getattr(request, "request", None)
    if http_request is None:
        http_request = Request({"type": "http", "headers": [], "client": ("unknown", 0)})
    rate_limit(http_request)
    with closing(require_capacity()) as capacity:
        next(capacity)
        yield http_request


async def upload_pdf_files(
    files: list[str] | None,
    session_id: str | None = None,
    request: gr.Request = None,
) -> tuple[str, str, dict]:
    session_id = ensure_session_id(session_id)
    try:
        with gradio_operation(request, check_upload_rate_limit) as http_request, ExitStack() as opened:
            workspace_id = workspace_session_id(http_request, session_id)
            if not files or len(files) > MAX_PDF_FILES:
                raise HTTPException(400, f"Select between 1 and {MAX_PDF_FILES} PDF files.")
            uploads = []
            for file_item in files:
                file_path = file_item if isinstance(file_item, str) else file_item.name
                file = opened.enter_context(open(file_path, "rb"))
                uploads.append(UploadFile(file=file, filename=os.path.basename(file_path)))
            vector_service = await run_in_threadpool(get_vector_registry().get_or_create, workspace_id)
            result = await upload_pdf(files=uploads, _=None,
                                      pdf_processor=get_pdf_processor(), vector_service=vector_service)
        return (
            f"### Document processing complete\n{result.message}\n\nTotal chunks: {result.chunks_created}",
            session_id,
            {"status": "success", **result.model_dump(), "session_id": session_id},
        )
    except HTTPException as exc:
        message = str(exc.detail)
    except Exception:
        logger.exception("Gradio document upload failed")
        message = "Unable to process the documents. Please retry."
    return message, session_id, {"status": "error", "message": message}


async def stream_chat_response(
    question: str,
    model: str | None,
    knowledge_mode: str,
    include_sources: bool,
    history: list[tuple[str, str]] | list[dict],
    session_id: str | None = None,
    request: gr.Request = None,
) -> AsyncGenerator[tuple[list, str, str], None]:
    session_id = ensure_session_id(session_id)
    current_history = []
    for item in list(history or [])[-100:]:
        if isinstance(item, dict):
            current_history.append(item)
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            current_history.extend([{"role": "user", "content": item[0]},
                                    {"role": "assistant", "content": item[1]}])
    try:
        with gradio_operation(request, check_ask_rate_limit) as http_request:
            workspace_id = workspace_session_id(http_request, session_id)
            question_request = QuestionRequest(question=question, model=model,
                                              include_sources=include_sources,
                                              hybrid_mode="hybrid" in knowledge_mode.lower())
            vector_service = await run_in_threadpool(get_vector_registry().get_or_create, workspace_id)
            if not vector_service.is_ready:
                raise HTTPException(400, "Upload PDF documents before asking a question.")
            with closing(require_chat_turn(vector_service)) as turn:
                next(turn)
                llm_service = get_llm_service(vector_service)
                current_history.extend([{"role": "user", "content": question_request.question},
                                        {"role": "assistant", "content": ""}])
                async for raw_event in _stream_pipeline(
                    question_request.question, question_request.model, include_sources,
                    question_request.hybrid_mode, vector_service, llm_service,
                ):
                    event_name, data_line = raw_event.strip().split("\n", 1)
                    event = json.loads(data_line.removeprefix("data: "))
                    kind = event_name.removeprefix("event: ")
                    if kind == "status":
                        yield current_history, event.get("message", "Processing…"), session_id
                    elif kind == "done":
                        current_history[-1] = {"role": "assistant", "content": event["answer"]}
                        yield current_history, "Answer complete", session_id
                    elif kind == "error":
                        yield current_history, event.get("message", "Unable to complete the answer."), session_id
    except ValidationError:
        yield current_history, "Enter a question of 1–2000 characters and a valid model selection.", session_id
    except HTTPException as exc:
        yield current_history, str(exc.detail), session_id
    except Exception:
        logger.exception("Gradio chat failed")
        yield current_history, "Unable to complete the answer. Please retry.", session_id


def get_system_status(session_id: str | None = None, request: gr.Request = None) -> dict:
    session_id = ensure_session_id(session_id)
    with gradio_operation(request, check_upload_rate_limit) as http_request:
        vector_service = get_vector_registry().get_or_create(workspace_session_id(http_request, session_id))
        is_ready = vector_service.is_ready
        return {
            "status": "ready" if is_ready else "waiting",
            "message": "PDF loaded and ready for questions" if is_ready else "No PDF loaded. Please upload a PDF first.",
            "pdf_loaded": is_ready,
            "model": settings.default_model,
            "documents_loaded": vector_service.document_count,
            "server_boot_id": SERVER_BOOT_ID,
            "session_id": session_id,
        }


def clear_chat(history, session_id: str, request: gr.Request = None):
    try:
        with gradio_operation(request, check_ask_rate_limit) as http_request:
            workspace_id = workspace_session_id(http_request, ensure_session_id(session_id))
            vector_service = get_vector_registry().get_or_create(workspace_id)
            with closing(require_chat_turn(vector_service)) as turn:
                next(turn)
                get_llm_service(vector_service).clear_conversation()
        return [], "Chat cleared."
    except HTTPException as exc:
        return history, str(exc.detail)


def delete_documents(session_id: str | None, request: gr.Request = None):
    session_id = ensure_session_id(session_id)
    try:
        with gradio_operation(request, check_upload_rate_limit) as http_request:
            get_vector_registry().delete_session(workspace_session_id(http_request, session_id))
    except HTTPException as exc:
        return gr.skip(), gr.skip(), gr.skip(), gr.skip(), str(exc.detail)
    except OSError:
        logger.warning("Could not delete the Gradio document index")
        return gr.skip(), gr.skip(), gr.skip(), gr.skip(), "Could not delete the document index. Please retry."
    return ensure_session_id(None), None, {}, [], "Indexed documents and chat cleared."


def get_available_models_info() -> dict:
    models_list = []
    for prov_name, prov in AI_PROVIDERS.items():
        enabled = provider_has_credentials(prov)
        for m in prov.models:
            models_list.append({
                "id": m,
                "name": m,
                "provider": prov_name,
                "is_default": m == settings.default_model,
                "is_available": enabled,
            })
    return {
        "models": models_list,
        "default_model": settings.default_model,
    }

def get_metrics_summary() -> dict:
    chain = get_embedding_fallback_chain()
    emb_names = {p.name for p, _ in chain}
    provider_rows = []

    for name, prov in AI_PROVIDERS.items():
        llm_ok = provider_has_credentials(prov)
        emb_ok = name in emb_names
        if llm_ok and emb_ok:
            st = "working"
        elif llm_ok or emb_ok:
            st = "partial"
        else:
            st = "unavailable"
        provider_rows.append({
            "id": name,
            "display_name": name.replace("_", " ").title(),
            "llm_ready": llm_ok,
            "embedding_ready": emb_ok,
            "status": st,
        })

    total_pdf, total_chats = read_counters()
    usable = sum(1 for r in provider_rows if r["status"] in ("working", "partial"))
    overall = "ok" if usable else "degraded"
    return {
        "status": overall,
        "providers_total": len(provider_rows),
        "working_providers": usable,
        "app_version": settings.app_version,
        "default_model": settings.default_model,
        "providers_detail": provider_rows,
        "pipeline_agents": 7,
        "embedding_chain_steps": len(chain),
        "total_pdf_uploads": total_pdf,
        "total_chat_completions": total_chats,
        "server_boot_id": SERVER_BOOT_ID,
    }

def create_gradio_app() -> gr.Blocks:
    with gr.Blocks(title="DocumentRAG Backend Engine", delete_cache=(3600, 3600)) as demo:

        session_state = gr.State(lambda: str(uuid.uuid4()))

        with gr.Column(elem_classes=["main-header"]):
            gr.Markdown(
                """
                # ⚡ DocumentRAG AI Backend Engine
                **Enterprise Multi-Document PDF RAG Platform powered by 7-Agent Pipeline & Multi-Provider LLM Failover**
                """
            )
            gr.HTML(
                """
                <div class="badge-bar">
                    <span class="badge">🤖 7-Stage Agent Pipeline</span>
                    <span class="badge">⚡ FAISS Vector Search</span>
                    <span class="badge">🔄 5-Provider Failover</span>
                    <span class="badge">📖 Hybrid Brain Knowledge</span>
                    <span class="badge">🤗 Hugging Face Spaces Ready</span>
                </div>
                """
            )

        with gr.Tabs() as tabs:

            with gr.Tab("📄 PDF Document Upload", id="tab_upload"):
                gr.Markdown(
                    f"""
                    ### Upload & Index PDF Documents
                    Upload up to **{MAX_PDF_FILES} PDF documents** (cumulative size <= **50 MB**). The workspace extracts and indexes readable PDF text.
                    """
                )
                with gr.Row():
                    with gr.Column(scale=2):
                        file_input = gr.File(
                            file_count="multiple",
                            file_types=[".pdf"],
                            label=f"Select PDF Files (Max {MAX_PDF_FILES} files, combined <= 50MB)",
                        )
                        upload_button = gr.Button("⚙️ Upload & Build Vector Index", variant="primary", size="lg")
                        delete_button = gr.Button("Delete indexed documents and chat", variant="stop")
                    
                    with gr.Column(scale=3):
                        upload_output_md = gr.Markdown("📌 *Upload document files to get started...*")
                        upload_meta_json = gr.JSON(label="Processing & Document Metadata", value={})

                upload_button.click(
                    fn=upload_pdf_files,
                    inputs=[file_input, session_state],
                    outputs=[upload_output_md, session_state, upload_meta_json],
                    api_name="upload",
                )

            with gr.Tab("💬 RAG Chat & Pipeline", id="tab_chat"):
                with gr.Row():
                    with gr.Column(scale=3):
                        chatbot_options = {
                            "height": 480,
                            "label": "DocumentRAG 7-Agent Pipeline Response",
                        }
                        chatbot = gr.Chatbot(**chatbot_options)
                        status_text = gr.Markdown("💡 *Ready for questions.*")

                        with gr.Row():
                            question_input = gr.Textbox(
                                placeholder="Ask a question about your uploaded PDF documents...",
                                label="Your Question",
                                lines=2,
                                scale=4,
                            )
                            submit_button = gr.Button("🚀 Submit", variant="primary", scale=1)

                        with gr.Row():
                            clear_button = gr.Button("🧹 Clear Chat History", variant="secondary", size="sm")

                    with gr.Column(scale=1):
                        gr.Markdown("### ⚙️ Generation Settings")
                        model_dropdown = gr.Dropdown(
                            choices=ALL_MODEL_CHOICES,
                            value=None,
                            label="Select AI Model",
                            info="Leave empty to use the default configured provider.",
                        )
                        knowledge_mode_radio = gr.Radio(
                            choices=[
                                "Hybrid Brain (PDF + Pretrained World Knowledge)",
                                "Strict to Source (PDF Document Only)",
                            ],
                            value="Strict to Source (PDF Document Only)",
                            label="Knowledge Retrieval Mode",
                            info="Hybrid synthesizes general AI knowledge with document facts.",
                        )
                        sources_checkbox = gr.Checkbox(
                            value=True,
                            label="Include Source Citations",
                            info="Show PDF filenames, page numbers, and retrieved excerpts.",
                        )
                        
                        session_display = gr.Textbox(
                            label="Active Session ID",
                            interactive=False,
                            info="Isolated FAISS index container key",
                        )

                submit_event = submit_button.click(
                    fn=stream_chat_response,
                    inputs=[
                        question_input,
                        model_dropdown,
                        knowledge_mode_radio,
                        sources_checkbox,
                        chatbot,
                        session_state,
                    ],
                    outputs=[chatbot, status_text, session_state],
                    api_name="ask",
                )
                
                submit_event.then(lambda: "", outputs=[question_input])

                question_input.submit(
                    fn=stream_chat_response,
                    inputs=[
                        question_input,
                        model_dropdown,
                        knowledge_mode_radio,
                        sources_checkbox,
                        chatbot,
                        session_state,
                    ],
                    outputs=[chatbot, status_text, session_state],
                ).then(lambda: "", outputs=[question_input])

                clear_button.click(clear_chat, inputs=[chatbot, session_state], outputs=[chatbot, status_text])
                delete_button.click(
                    delete_documents, inputs=[session_state],
                    outputs=[session_state, file_input, upload_meta_json, chatbot, upload_output_md],
                    api_name=False,
                )

            with gr.Tab("📊 System Status & Metrics", id="tab_metrics"):
                gr.Markdown("### 🔍 System Operational Diagnostics & Provider Health")
                refresh_metrics_btn = gr.Button("🔄 Refresh System Metrics", variant="secondary")

                with gr.Row():
                    status_json_output = gr.JSON(label="Current Session Vector Index Status")
                    summary_json_output = gr.JSON(label="AI Provider Health & Metrics Summary")

                refresh_metrics_btn.click(
                    fn=get_system_status,
                    inputs=[session_state],
                    outputs=[status_json_output],
                    api_name="status",
                ).then(
                    fn=get_metrics_summary,
                    inputs=[],
                    outputs=[summary_json_output],
                    api_name="runtime_summary",
                )

        demo.load(
            fn=get_system_status,
            inputs=[session_state],
            outputs=[status_json_output],
        ).then(
            fn=get_metrics_summary,
            inputs=[],
            outputs=[summary_json_output],
        ).then(
            fn=ensure_session_id,
            inputs=[session_state],
            outputs=[session_display],
        ).then(
            fn=zerogpu_probe,
            inputs=[],
            outputs=[],
        )

        gr.Button("get_models_hidden", visible=False).click(
            fn=get_available_models_info,
            inputs=[],
            outputs=[summary_json_output],
            api_name="models",
        )

    return demo

demo = create_gradio_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", os.environ.get("SERVER_PORT", 7860)))
    prune_stale_session_indexes()
    demo.queue(max_size=32, default_concurrency_limit=settings.max_concurrent_requests)
    gateway_secret = settings.workspace_gateway_secret
    auth_dependency = None
    blocked_paths = None
    if gateway_secret is not None:
        from functools import partial

        auth_dependency = partial(gateway_user, secret=gateway_secret)
        blocked_paths = [os.path.abspath(gr.utils.get_upload_folder())]
    with maintain_session_retention(get_vector_registry()):
        demo.launch(server_name="0.0.0.0", server_port=port, ssr_mode=False,
                    max_file_size=settings.max_file_size,
                    auth_dependency=auth_dependency, blocked_paths=blocked_paths,
                    app_kwargs={"middleware": [Middleware(BodyLimitMiddleware)]})
