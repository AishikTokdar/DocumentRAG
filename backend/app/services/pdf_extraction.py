"""Enforce a wall-clock timeout around native PDF parsing, including individual pages."""

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from ..config import get_settings


def prepare_space_ocr() -> None:
    if not os.getenv("SPACE_ID") or not get_settings().pdf_ocr_enabled:
        return
    try:
        from liteparse import models

        if any(m.name == "ocria-nano" and m.version == "1.5.2" and m.complete for m in models.list()):
            return
        subprocess.run(
            [sys.executable, "-c", "from liteparse import models; models.pull('ocria-nano@1.5.2')"],
            timeout=180,
            check=True,
        )
    except (ImportError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        logging.getLogger(__name__).warning(
            "Space OCR setup failed (%s). Native PDF extraction remains available.",
            type(exc).__name__,
        )


def _run_worker(
    path: str, max_pages: int, max_chars: int, memory: int, timeout: int, targets: str = ""
) -> dict:
    worker_environment = {
        name: os.environ[name]
        for name in (
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "TMPDIR",
            "LANG",
            "LC_ALL",
            "LD_LIBRARY_PATH",
            "DYLD_LIBRARY_PATH",
        )
        if name in os.environ
    }
    if targets:
        for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
            if key in os.environ:
                worker_environment[key] = os.environ[key]
        worker_environment.update(RAYON_NUM_THREADS="1", OMP_NUM_THREADS="1", MALLOC_ARENA_MAX="2")
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(Path(__file__).with_name("pdf_extract_worker.py")),
                path,
                str(max_pages),
                str(max_chars),
                str(memory),
                str(timeout),
                *([targets] if targets else []),
            ],
            capture_output=True,
            env=worker_environment,
            timeout=timeout,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise ValueError("PDF extraction exceeded the processing limit") from None
    except subprocess.CalledProcessError:
        raise ValueError("PDF could not be parsed") from None
    data = json.loads(result.stdout)
    if "error" in data:
        raise ValueError(data["error"])
    return data


def _tokens(text: str) -> Counter:
    return Counter(re.findall(r"\w+|[^\s\w|*#]", text.casefold()))


def _merge_page(layout: dict, native: dict | None) -> dict:
    """Keep the original if layout parsing drops content, including signs and decimals."""
    if native is None:
        return {"page": layout["page"], "text": layout["text"], "ocr": True}

    original = native["text"]
    markdown = layout["text"]
    normalized = " ".join(original.casefold().split())
    lines = list(
        dict.fromkeys(
            line
            for line in layout["ocr_lines"]
            if " ".join(line.casefold().split()) not in normalized
        )
    )
    native_tokens = _tokens(original)
    layout_tokens = _tokens(markdown)
    if not native_tokens <= layout_tokens:
        markdown = original
        layout_tokens = native_tokens
    # Some figures contribute OCR items but no Markdown text.
    missing = _tokens("\n".join(lines)) - (layout_tokens - native_tokens)
    if missing:
        extra = [line for line in lines if any(token in missing for token in _tokens(line))]
        markdown += "\n\n" + "\n".join(extra)
    return {"page": native["page"], "text": markdown, "ocr": bool(lines), "image_lines": lines}


def extract_pdf(path: str) -> dict:
    settings = get_settings()
    data = _run_worker(
        path, settings.max_pdf_pages, settings.max_extracted_chars, settings.pdf_memory_limit_mb, 30
    )
    layout_pages = set(data.pop("layout_pages", []))
    pages = data["pages"]
    if settings.pdf_ocr_enabled and (layout_pages or not data["complete"]):
        present = {page["page"] for page in pages}
        targets = ",".join(
            str(i + 1) for i in range(data["total_pages"]) if i not in present or i in layout_pages
        )
        try:
            recognized = _run_worker(
                path,
                settings.max_pdf_pages,
                settings.max_extracted_chars,
                settings.pdf_ocr_memory_limit_mb,
                settings.pdf_ocr_timeout_seconds,
                targets,
            )
        except ValueError:
            if not pages:
                raise
            data["complete"] = False
        else:
            if recognized.get("text_limit_exceeded"):
                raise ValueError("PDF exceeds the extracted text limit")
            by_page = {page["page"]: page for page in pages}
            for layout in recognized["pages"]:
                number = layout["page"]
                by_page[number] = _merge_page(layout, by_page.get(number))
                layout_pages.discard(number)
            pages[:] = [by_page[n] for n in sorted(by_page)]
            if sum(len(p["text"]) for p in pages) > settings.max_extracted_chars:
                raise ValueError("PDF exceeds the extracted text limit")
            data["complete"] = not layout_pages and len(pages) == data["total_pages"]
    if not pages:
        raise ValueError("No readable text found. Try a clearer scan or a searchable PDF.")
    return data


def extract_pdf_bytes(data: bytes) -> dict:
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as file:
        file.write(data)
        path = file.name
    try:
        return extract_pdf(path)
    finally:
        os.unlink(path)
