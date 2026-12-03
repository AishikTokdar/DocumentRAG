from html import escape
from pathlib import Path
from string import Template

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse, HTMLResponse

from ..config import get_settings
from ..models import ModelInfo, ModelsResponse, StatusResponse
from ..services.llm_service import LLMService
from .runtime_summary import runtime_summary

router = APIRouter(tags=["Health & Operations"])
FRONTEND_INDEX = Path(__file__).resolve().parents[2] / "static" / "index.html"
BACKEND_DASHBOARD = Template(Path(__file__).with_name("backend_dashboard.html").read_text(encoding="utf-8"))
PROVIDER_STATUS_LABELS = {
    "working": "Ready",
    "partial": "Limited availability",
    "api_key_not_set": "Not configured",
    "invalid_api_key": "Key rejected",
    "unavailable": "Unavailable",
    "disabled": "Disabled",
}

@router.get("/", response_class=HTMLResponse)
def root() -> Response:
    if FRONTEND_INDEX.is_file():
        return FileResponse(FRONTEND_INDEX)
    summary = runtime_summary()
    providers = "".join(
        f"<tr><th scope=\"row\">{escape(row.display_name)}</th>"
        f"<td><span class=\"provider-state{' is-ready' if row.status == 'working' else ''}\">"
        f"{escape(PROVIDER_STATUS_LABELS.get(row.status, 'Unknown'))}</span></td></tr>"
        for row in summary.providers_detail
    )
    return HTMLResponse(
        BACKEND_DASHBOARD.substitute(
            version=escape(summary.app_version),
            uploads=f"{summary.total_pdf_uploads:,}",
            answers=f"{summary.total_chat_completions:,}",
            ready=summary.llm_providers_ready,
            provider_count=summary.providers,
            model=escape(summary.default_model),
            embedding_mode="Local" if summary.embedding_mode == "local" else "Remote with local fallback",
            upload_limit=f"{summary.rate_limit_upload_per_minute:,} per minute" if summary.rate_limit_upload_per_minute else "Off",
            answer_limit=f"{summary.rate_limit_ask_per_minute:,} per minute" if summary.rate_limit_ask_per_minute else "Off",
            providers=providers,
        ),
        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'"},
    )

@router.head("/", include_in_schema=False)
async def root_head():
    return Response(status_code=200)

@router.get("/health", response_model=StatusResponse)
async def health_check():
    from ..main import SERVER_BOOT_ID
    settings = get_settings()
    return StatusResponse(
        status="healthy",
        message="API process is running. Provider configuration is reported separately at /runtime-summary.",
        model=settings.default_model,
        server_boot_id=SERVER_BOOT_ID,
    )

@router.head("/health", include_in_schema=False)
async def health_head():
    return Response(status_code=200)

@router.get("/models", response_model=ModelsResponse)
async def list_models():
    settings = get_settings()
    models = LLMService.get_available_models()
    model_infos = [
        ModelInfo(
            id=m["id"],
            name=m["name"],
            provider=m["provider"],
            is_default=m["is_default"],
            is_available=m.get("is_available", True),
            api_key_env=m.get("api_key_env"),
            access_tier=m.get("access_tier", "free"),
            is_preview=m.get("is_preview", False),
        )
        for m in models
    ]
    
    return ModelsResponse(
        models=model_infos,
        default_model=settings.default_model
    )

@router.get("/pipeline-info")
async def pipeline_info():
    stages: list[dict] = [
        {
            "order": 1,
            "name": "Extractor",
            "description": "Retrieves relevant document chunks from the FAISS vector store via similarity search.",
        },
        {
            "order": 2,
            "name": "Analyzer",
            "description": "Filters duplicates and low-quality chunks; scores remaining chunks for relevance.",
        },
        {
            "order": 3,
            "name": "Preprocessor",
            "description": "Normalizes unicode, collapses whitespace, and trims excessively long chunks.",
        },
        {
            "order": 4,
            "name": "Optimizer",
            "description": "Reorders chunks by relevance and trims combined context to fit the token budget.",
        },
        {
            "order": 5,
            "name": "Synthesizer",
            "description": "Generates a comprehensive answer using the selected LLM and optimized context.",
        },
        {
            "order": 6,
            "name": "Validator",
            "description": "Quality-checks length, coherence, and uncertainty markers in the answer.",
        },
        {
            "order": 7,
            "name": "Assembler",
            "description": "Packages answer with source citations, model info, and pipeline telemetry.",
        },
    ]
    return {"pipeline": stages, "total_agents": len(stages)}
