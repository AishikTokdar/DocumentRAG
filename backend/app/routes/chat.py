"""
Chat Routes

Endpoints for asking questions and receiving AI answers (JSON and SSE streaming).
"""

import json
import logging
import time
from collections.abc import AsyncGenerator
from functools import partial

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from ..agents.base_agent import AgentResult
from ..agents.pipeline import AgentPipeline
from ..models import AnswerResponse, QuestionRequest
from ..services.ip_rate_limit import check_ask_rate_limit
from ..services.llm_service import SAFETY_REFUSAL, LLMService
from ..services.moderation import content_allowed
from ..services.request_limits import run_bounded_worker
from ..services.usage_counters import increment_chat_completions
from ..services.vector_store import VectorStoreService
from .upload import get_vector_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["RAG Chat & Reasoning"])

def get_llm_service(vector_service: VectorStoreService = Depends(get_vector_service)) -> LLMService:
    with vector_service._write_lock:
        service = getattr(vector_service, "chat_service", None)
        if service is None:
            service = LLMService()
            vector_service.chat_service = service
        return service

def require_chat_turn(vector_service: VectorStoreService = Depends(get_vector_service)):
    lock = vector_service.operation_lock
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "A response is already in progress for these documents.")
    try:
        if vector_service._retired:
            raise HTTPException(409, "Document session has been retired. Re-upload documents.")
        yield
    finally:
        lock.release()

@router.post("/ask", response_model=AnswerResponse, dependencies=[Depends(require_chat_turn)])
async def ask_question(
    request: QuestionRequest,
    _: None = Depends(check_ask_rate_limit),
    vector_service: VectorStoreService = Depends(get_vector_service),
    llm_service: LLMService = Depends(get_llm_service),
):
    require_current_corpus(vector_service, request.corpus_id)

    try:
        if not await content_allowed(request.question, "question"):
            return AnswerResponse(answer=SAFETY_REFUSAL, model_used="none")
        pipeline = AgentPipeline(vector_service, llm_service)
        result = await run_bounded_worker(partial(
            pipeline.run,
            question=llm_service.contextual_question(request.question),
            original_question=request.question,
            model=request.model,
            include_sources=request.include_sources,
            hybrid_mode=request.hybrid_mode,
        ))

        if not result.success:
            raise HTTPException(
                status_code=500,
                detail="Failed to generate answer. Please try again shortly.",
            )

        answer = result.answer or ""
        if answer == SAFETY_REFUSAL or not await content_allowed(
            answer, "answer", sources=result.sources, source_details=result.source_details,
        ):
            return AnswerResponse(answer=SAFETY_REFUSAL, model_used="none")
        llm_service.remember_turn(request.question, answer)
        increment_chat_completions()

        return AnswerResponse(
            answer=answer,
            model_used=result.model_used,
            processing_time=result.processing_time,
            sources=result.sources,
            source_details=result.source_details,
            warnings=result.context.get("warnings"),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error processing question")
        raise HTTPException(
            status_code=500,
            detail="Unable to process the question. Please try again shortly.",
        ) from e

async def _stream_pipeline(
    question: str,
    model: str | None,
    include_sources: bool,
    hybrid_mode: bool,
    vector_service: VectorStoreService,
    llm_service: LLMService,
) -> AsyncGenerator[str, None]:
    original_question = question
    question = llm_service.contextual_question(question)
    start = time.monotonic()

    def sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data)}\n\n"

    yield sse("status", {"stage": "starting", "message": "Finding relevant passages…"})

    try:
        if not await content_allowed(original_question, "question"):
            yield sse("done", {"answer": SAFETY_REFUSAL, "model_used": "none"})
            return
        pipeline = AgentPipeline(vector_service, llm_service)
        context: dict = {
            "question": question,
            "original_question": original_question,
            "model": model,
            "include_sources": include_sources,
            "hybrid_mode": hybrid_mode,
            "retrieval_k": pipeline.retrieval_k,
        }
        results: list[AgentResult] = []
        total_ms = 0.0

        ok, chunks, ms, err = await run_in_threadpool(
            pipeline._step, pipeline.extractor, question, context, results
        )
        total_ms += ms
        if not ok:
            yield sse("error", {"message": "The response could not be completed. Please retry."})
            return

        yield sse("status", {"stage": "prepare", "message": "Preparing source evidence…"})
        ok, filtered, ms, err = await run_in_threadpool(
            pipeline._step, pipeline.analyzer, chunks, context, results
        )
        total_ms += ms
        if not ok:
            yield sse("error", {"message": "The response could not be completed. Please retry."})
            return

        ok, cleaned, ms, err = await run_in_threadpool(
            pipeline._step, pipeline.preprocessor, filtered, context, results
        )
        total_ms += ms
        if not ok:
            yield sse("error", {"message": "The response could not be completed. Please retry."})
            return

        ok, optimised_pair, ms, err = await run_in_threadpool(
            pipeline._step, pipeline.optimizer, (question, cleaned), context, results
        )
        total_ms += ms
        if not ok:
            yield sse("error", {"message": "The response could not be completed. Please retry."})
            return

        stream_question, optimised_chunks = optimised_pair
        answer = None
        model_used = None
        stream_warnings: list[str] = list(context.get("warnings", []))
        async for event in llm_service.stream_answer_with_failover(
            question=stream_question,
            context_docs=optimised_chunks,
            model=model,
            hybrid_mode=hybrid_mode,
            original_question=original_question,
        ):
            if event.get("type") == "status":
                yield sse("status", {"stage": event.get("stage"), "message": event.get("message")})
            elif event.get("type") == "warning":
                msg = event.get("message", "")
                if msg:
                    stream_warnings.append(msg)
                    yield sse("warning", {"message": msg})
            elif event.get("type") == "complete":
                model_used = event.get("model_used")
                answer = event.get("answer")
                if event.get("warnings"):
                    for w in event.get("warnings") or []:
                        if w not in stream_warnings:
                            stream_warnings.append(w)

        if not isinstance(answer, str):
            raise RuntimeError("The model stream ended without a final answer")
        context["model_used"] = model_used
        context["answer_length"] = len(answer)
        context["warnings"] = stream_warnings

        ok, validated, ms, err = await run_in_threadpool(
            pipeline._step, pipeline.validator, answer, context, results
        )
        total_ms += ms
        if not ok:
            yield sse("error", {"message": "The response could not be completed. Please retry."})
            return

        ok, assembled, ms, err = await run_in_threadpool(
            pipeline._step, pipeline.assembler, validated, context, results
        )
        total_ms += ms
        if not ok:
            yield sse("error", {"message": "The response could not be completed. Please retry."})
            return

        answer = assembled.get("answer", answer)
        if answer == SAFETY_REFUSAL or not await content_allowed(
            answer, "answer", sources=assembled.get("sources"), source_details=assembled.get("source_details"),
        ):
            yield sse("done", {"answer": SAFETY_REFUSAL, "model_used": "none"})
            return
        increment_chat_completions()
        llm_service.remember_turn(original_question, answer)
        yield sse(
            "done",
            {
                "answer": answer,
                "model_used": assembled.get("model_used") or context.get("model_used"),
                "processing_time": round(time.monotonic() - start, 3),
                "sources": assembled.get("sources"),
                "source_details": assembled.get("source_details"),
                "warnings": context.get("warnings") or None,
            },
        )

    except HTTPException as exc:
        yield sse("error", {"message": exc.detail})
    except Exception:
        logger.exception("Streaming pipeline error")
        yield sse("error", {"message": "The response could not be completed. Please retry."})

def require_current_corpus(vector_service: VectorStoreService, expected: str | None) -> None:
    if expected is not None and expected != vector_service.corpus_id:
        raise HTTPException(409, "The documents changed in this workspace. Reload before asking another question.")
    if not vector_service.is_ready:
        raise HTTPException(400, "No PDF has been loaded. Please upload a PDF first.")


@router.post("/ask/stream", dependencies=[Depends(require_chat_turn)])
async def ask_question_stream(
    request: QuestionRequest,
    _: None = Depends(check_ask_rate_limit),
    vector_service: VectorStoreService = Depends(get_vector_service),
    llm_service: LLMService = Depends(get_llm_service),
):
    require_current_corpus(vector_service, request.corpus_id)

    return StreamingResponse(
        _stream_pipeline(
            question=request.question,
            model=request.model,
            include_sources=request.include_sources,
            hybrid_mode=request.hybrid_mode,
            vector_service=vector_service,
            llm_service=llm_service,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

@router.delete("/chat/history", dependencies=[Depends(require_chat_turn)])
async def clear_chat_history(llm_service: LLMService = Depends(get_llm_service)):
    llm_service.clear_conversation()
    return {"status": "cleared"}
