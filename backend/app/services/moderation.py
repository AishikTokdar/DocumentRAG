"""Optional application-level content decisions from an operator-run local service."""

from typing import Any, Literal

import httpx
from fastapi import HTTPException

from ..config import get_settings


async def content_allowed(
    text: str,
    stage: Literal["question", "answer"],
    *,
    sources: list[str] | None = None,
    source_details: list[dict[str, Any]] | None = None,
) -> bool:
    endpoint = get_settings().moderation_url
    if endpoint is None:
        return True

    try:
        async with httpx.AsyncClient(timeout=3.0, trust_env=False, follow_redirects=False) as client:
            response = await client.post(str(endpoint), json={
                "stage": stage, "text": text, "sources": sources, "source_details": source_details,
            })
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict) and type(payload.get("allowed")) is bool:
                return payload["allowed"]
    except (ValueError, httpx.HTTPError):
        pass
    raise HTTPException(503, "Content checks are temporarily unavailable. Please retry.")
