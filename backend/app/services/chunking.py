"""Use the retained MiniLM tokenizer to avoid silent embedding truncation."""

import re
from functools import lru_cache

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from transformers import AutoTokenizer

LOCAL_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
LOCAL_EMBEDDING_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
_HEADINGS = re.compile(
    r"(?m)^(?:#{1,3}\s+.+|(?:\d+(?:\.\d+)*\.?\s+)?(?:Overview|Introduction|Scope|Definitions|Requirements|Procedure|Policy|Responsibilities|Appendix|References|Summary|Conclusions?))\s*$",
    re.I,
)


@lru_cache(maxsize=1)
def embedding_tokenizer():
    return AutoTokenizer.from_pretrained(
        LOCAL_EMBEDDING_MODEL, revision=LOCAL_EMBEDDING_REVISION, trust_remote_code=False
    )


@lru_cache(maxsize=16)
def document_splitter(chunk_size: int = 224, overlap: int = 32):
    tokenizer = embedding_tokenizer()
    return RecursiveCharacterTextSplitter(
        chunk_size=min(254, chunk_size),
        chunk_overlap=min(overlap, chunk_size - 1),
        length_function=lambda text: len(
            tokenizer.encode(text, add_special_tokens=False, verbose=False)
        ),
        separators=["\n\n", "\n", ". ", "; ", " ", ""],
    )


def format_breadcrumb(meta: dict) -> str:
    source = meta.get("source_file") or meta.get("document_id") or "Document"
    page = meta.get("page")
    page_label = f"Page {page + 1}" if isinstance(page, int) else "Page 1"
    section = meta.get("section")
    if section:
        clean_section = re.sub(r"^#{1,6}\s*", "", str(section)).strip()
        return f"[Document: {source} | {page_label} | Section: {clean_section}]"
    return f"[Document: {source} | {page_label}]"


_TABLE = re.compile(
    r"(?m)^\|[^\n]+\|[ \t]*\n\|(?:[ \t]*:?-+:?[ \t]*\|)+[ \t]*(?:\n\|[^\n]+\|[ \t]*)+"
)


def _blocks(text: str, image_lines):
    """Separate tables, headings and OCR passages before applying token limits."""
    boundaries = {0, len(text)}
    boundaries.update(m.start() for m in _HEADINGS.finditer(text))
    for match in _TABLE.finditer(text):
        boundaries.update(match.span())
    image_phrases = {" ".join(line.split()) for line in image_lines}
    if image_lines:
        boundaries.update(m.end() for m in re.finditer(r"\n{2,}", text))
    offsets = sorted(boundaries)
    pending: list[str] = []
    previous = False
    for start, end in zip(offsets, offsets[1:], strict=False):
        part = text[start:end].strip()
        if not part:
            continue
        normalized = " ".join(part.split())
        image = any(phrase in normalized for phrase in image_phrases)
        table = _TABLE.fullmatch(part)
        if pending and (table or previous != image or _HEADINGS.match(part)):
            yield "\n\n".join(pending), "text", previous
            pending = []
        if table:
            yield part, "table", image
        else:
            pending.append(part)
            previous = image
    if pending:
        yield "\n\n".join(pending), "text", previous


def _table_parts(text: str, budget: int, splitter):
    """Repeat column names on each group of complete rows."""
    tokenizer = embedding_tokenizer()

    def size(value):
        return len(tokenizer.encode(value, add_special_tokens=False, verbose=False))

    lines = text.splitlines()
    header = "\n".join(lines[:2])
    remaining = budget - size(header)
    if remaining < min(8, budget):
        yield from splitter.split_text(text)
        return
    rows: list[str] = []
    used = 0
    for row in lines[2:]:
        cost = size(row)
        if rows and used + cost > remaining:
            yield "\n".join([header, *rows])
            rows = []
            used = 0
        if cost > remaining:
            for fragment in document_splitter(remaining, 0).split_text(row):
                yield header + "\n" + fragment
        else:
            rows.append(row)
            used += cost
    if rows:
        yield "\n".join([header, *rows])


def split_documents(
    documents: list[Document], chunk_size: int = 224, overlap: int = 32
) -> list[Document]:
    if not documents:
        return []
    splitter = document_splitter(chunk_size, overlap)
    chunks: list[Document] = []
    for doc in documents:
        base = dict(doc.metadata)
        image_lines = base.pop("image_lines", ())
        section = base.get("section")
        for index, (text, kind, image) in enumerate(_blocks(doc.page_content, image_lines)):
            meta = dict(base)
            if _HEADINGS.match(text.splitlines()[0]):
                section = text.splitlines()[0]
            if section:
                meta["section"] = section
            if image_lines:
                meta["ocr"] = image
                meta["embedded_image"] = image
            meta["block_type"] = kind
            source = meta.get("source_file") or meta.get("document_id") or "doc"
            meta["parent_id"] = f"{source}:p{meta.get('page', 0)}:s{index}"
            meta["parent_content"] = text
            parts = (
                _table_parts(text, min(254, chunk_size), splitter)
                if kind == "table"
                else splitter.split_text(text)
            )
            chunks.extend(Document(page_content=part, metadata=dict(meta)) for part in parts)
    for chunk in chunks:
        breadcrumb = format_breadcrumb(chunk.metadata)
        chunk.metadata["breadcrumb"] = breadcrumb
        chunk.metadata["child_content"] = chunk.page_content
        if not chunk.page_content.startswith("[Document:"):
            chunk.page_content = f"{breadcrumb}\n{chunk.page_content}"
    return chunks
