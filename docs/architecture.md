# DocumentRAG architecture

[README](../README.md) · [Project metrics](metrics.md) · [Backend deployment](../backend/README.md) · [Frontend deployment](../frontend/README.md)

## System architecture

DocumentRAG is a document-first RAG workspace for questions, comparisons, and summaries across a small set of PDFs. The React frontend handles upload, chat, citation inspection, and Markdown, text, and PDF exports. FastAPI extracts and indexes passages, retrieves evidence for each question, and returns a checked answer. The default CPU embedding model is `sentence-transformers/all-MiniLM-L6-v2`. The selected Gemini, Groq, or OpenRouter chat provider receives the question and relevant excerpts for generation and evidence verification.

```mermaid
flowchart TD
    subgraph Client["Browser"]
        Chat["React workspace"]
        History["IndexedDB conversation archive"]
        Exports["Markdown · text · PDF exports"]
        Chat <--> History
        Chat --> Exports
    end
    subgraph Backend["FastAPI backend"]
        API["REST and SSE routes"]
        Ingest["Upload and PDF extraction"]
        Session["Session-scoped FAISS and BM25 index"]
        Answer["Retrieval, synthesis, and verification"]
        API --> Ingest --> Session
        API --> Answer
        Session -->|"Ranked passages"| Answer
        Answer -->|"Answer, warnings, and page references"| API
    end
    Provider["Configured chat provider"]
    Chat -->|"Session capability and request"| API
    API -->|"Status, answer, and citations"| Chat
    Answer -->|"Question and relevant excerpts"| Provider
    Provider -->|"Draft and verification results"| Answer
```

## PDF ingestion and retrieval

```mermaid
flowchart LR
    Upload["POST /upload"] --> Parse["Bounded PDF worker"]
    Parse --> Chunk["Tokenizer-aware, page-tagged chunks"]
    Chunk --> Dense["CPU embeddings → FAISS"]
    Chunk --> Sparse["BM25 term index"]
    Query["Question"] --> Dense
    Query --> Sparse
    Dense --> Fusion["Reciprocal Rank Fusion"]
    Sparse --> Fusion
    Fusion --> Evidence["Ranked, source-balanced evidence"]
```

A searchable text layer is required. The upload response reports the coverage of each indexed file and a corpus ID. Dense retrieval finds related passages. BM25 helps preserve exact matches such as identifiers and clause numbers. Reciprocal Rank Fusion combines the rankings, and comparison requests can retain candidates from smaller documents. The pipeline packs the selected excerpts into its evidence budget. [PDF processing](../backend/app/services/pdf_processor.py) · [Hybrid retrieval](../backend/app/services/hybrid_retrieval.py)

## Seven-stage answer pipeline

```mermaid
flowchart TD
    Extractor["1. Extractor · retrieve candidate passages"]
    Analyzer["2. Analyzer · select relevant, diverse evidence"]
    Preprocessor["3. Preprocessor · normalize passage text"]
    Optimizer["4. Optimizer · fit evidence to the token budget"]
    Synthesizer["5. Synthesizer · draft and ground the answer"]
    Validator["6. Validator · check the answer before delivery"]
    Assembler["7. Assembler · format citations and response metadata"]
    Extractor --> Analyzer --> Preprocessor --> Optimizer
    Optimizer --> Synthesizer --> Validator --> Assembler
```

**Strict to Source** is the default API mode. It answers from evidence in the PDFs and can withhold unsupported claims. **Hybrid Brain** can add labeled background knowledge. Evidence IDs tie claims to passages, and verification checks quotes, numbers, and whether a passage supports the claim. Bounded recovery can repair a claim or retrieve more evidence before it is checked again. Comparison requests can produce a Markdown table with one column per document and citations within the cells. [Pipeline implementation](../backend/app/agents/pipeline.py) · [Grounding and recovery](../backend/app/services/llm_service.py)

## Answer delivery and session state

```mermaid
sequenceDiagram
    actor User
    participant Web as Browser
    participant API as FastAPI
    participant LLM as Chat provider
    User->>Web: Ask about the loaded PDFs
    Web->>API: POST /ask/stream with current corpus ID
    API-->>Web: status events
    API->>LLM: Generate and verify using selected evidence
    LLM-->>API: Draft and verification results
    API-->>Web: done with checked answer, citations, and warnings
    Web-->>User: Show the answer and source excerpts
```

The streaming route sends progress while the answer is being checked. The final `done.answer` is the answer the browser displays and can save. The JSON route returns its final answer in one response. A request with a stale corpus ID receives HTTP 409 so the client can reload the workspace before asking again.

The browser sends its anonymous session capability in `X-Chat-Session-Id`. Tabs in the same browser profile can share that session. Restoring a conversation for continued chat requires a matching corpus. Unmatched archives can still be read and exported. Reset removes the server-side document state and starts a new browser session. Private multi-user deployments can bind sessions to authenticated gateway identities and disable browser archives. [Backend session and privacy settings](../backend/README.md#session-storage)

## API at a glance

| Endpoint | Purpose |
| --- | --- |
| `POST /upload` | Index searchable PDFs and return coverage and corpus identity. |
| `POST /ask` | Return a checked JSON answer with source details. |
| `POST /ask/stream` | Send progress, warnings, and the final answer using SSE. |
| `GET /status` | Read the active corpus, files, and browser-history policy. |
| `DELETE /chat/history` | Clear server-side conversation context and the answer cache. |
| `DELETE /session` | Remove the workspace's indexed documents and session state. |
| `GET /health`, `/models`, `/pipeline-info`, `/runtime-summary` | Read API health, model options, pipeline metadata, and runtime metrics. |
| `GET /docs` | Open the interactive API reference at the backend origin. |

See the [frontend guide](../frontend/README.md) and [backend guide](../backend/README.md) for hosted setup.
