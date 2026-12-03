"""
Optional on-disk cleanup for ``faiss_index/sessions/<uuid>/``.

With age-based retention enabled, startup removes stale indexes and invalid
session directories. The running service periodically expires idle sessions.

Why mtime: cheap heuristic for "not touched recently"; active users keep files fresh.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread

from ..config import get_settings
from .session_vector_registry import SessionVectorRegistry, is_valid_session_id
from .vector_store import VectorStoreService

logger = logging.getLogger(__name__)

def prune_stale_session_indexes(registry: SessionVectorRegistry | None = None) -> tuple[int, int]:
    settings = get_settings()
    max_age_days = int(settings.faiss_session_max_age_days)
    if max_age_days <= 0:
        return (0, 0)

    cutoff = time.time() - max_age_days * 86400
    removed_stale = registry.expire_memory_only_sessions(cutoff) if registry is not None else 0
    removed_junk = 0
    root = Path(VectorStoreService.sessions_directory()).resolve()
    if not root.is_dir():
        return (removed_stale, 0)

    for name in os.listdir(root):
        path = root / name
        try:
            if path.resolve() != path or not path.is_dir():
                continue
        except (OSError, RuntimeError):
            continue

        if not is_valid_session_id(name):
            if registry is not None:
                continue
            try:
                shutil.rmtree(path)
                removed_junk += 1
                logger.info("Removed non-UUID session dir: %s", name)
            except OSError as exc:
                logger.warning("Could not remove junk dir %s: %s", path, exc)
            continue

        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue

        if mtime < cutoff:
            try:
                if registry is None:
                    shutil.rmtree(path)
                    removed_stale += 1
                elif registry.expire_session(name, cutoff):
                    removed_stale += 1
            except OSError:
                logger.warning("Could not remove an expired session index")

    if removed_stale or removed_junk:
        logger.info(
            "FAISS session cleanup: %d stale (>%dd), %d junk dirs",
            removed_stale,
            max_age_days,
            removed_junk,
        )
    return (removed_stale, removed_junk)


@contextmanager
def maintain_session_retention(registry: SessionVectorRegistry) -> Iterator[None]:
    if get_settings().faiss_session_max_age_days <= 0:
        yield
        return
    stopped = Event()

    def sweep() -> None:
        while not stopped.wait(3600):
            try:
                prune_stale_session_indexes(registry)
            except OSError:
                logger.warning("Could not scan document session retention")

    worker = Thread(target=sweep, name="document-session-retention", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stopped.set()

def purge_all_session_indexes() -> int:
    root = VectorStoreService.sessions_directory()
    if not os.path.isdir(root):
        return 0

    count = 0
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if os.path.isdir(path):
            try:
                shutil.rmtree(path, ignore_errors=True)
                count += 1
            except OSError as exc:
                logger.warning("Could not purge session dir %s: %s", path, exc)

    logger.info("FAISS server restart purge: removed %d session directories", count)
    return count
