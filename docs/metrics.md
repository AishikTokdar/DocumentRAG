# DocumentRAG metrics

[README](../README.md) · [Architecture and API](architecture.md)

## Runtime metrics

The frontend's [API status page](http://localhost:5173/api-status) shows the backend connection, last health check, default model, provider readiness, and usage totals. The API-only backend dashboard at `/` also shows those totals. For machine-readable metrics, call [GET /runtime-summary](http://127.0.0.1:8000/runtime-summary) on the deployment's backend origin.

| Metric | API fields | Interpretation |
| --- | --- | --- |
| Usage | `total_pdf_uploads`, `total_chat_completions` | Successful upload requests and completed answers. A successful upload of several files counts once. Totals are deployment-wide and survive restarts when backend storage persists. |
| Service and model | `status`, `app_version`, `default_model` | Overall provider health, API version, and default model. `GET /health` separately reports API reachability. |
| Provider readiness | `providers`, `working`, `llm_providers_ready`, `providers_detail` | Catalog size, working count, and ready count. Working and partially available providers are counted as ready. Each row provides the provider ID, display name, status, and readiness flags for chat and remote embeddings. Readiness reflects credentials and observed failures. |
| Indexing | `embedding_model`, `embedding_mode`, `embedding_chain_steps`, `embedding_chunk_tokens`, `embedding_overlap_tokens` | Embedding model and mode, configured remote fallback steps, and tokenizer chunk settings. |
| Processing and capacity | `pipeline_agents`, `rate_limit_upload_per_minute`, `rate_limit_ask_per_minute`, `max_vector_sessions`, `faiss_session_max_age_days` | Pipeline stage count and configured request, session, and retention limits. |
| Per-answer timing | `processing_time` in `POST /ask` and SSE `done` | Seconds spent in the JSON pipeline or elapsed in the SSE handler. The timings have different measurement boundaries and exclude browser latency. |

The runtime endpoint reports counters and configuration for the deployment you query. [Response schema](../backend/app/models/schemas.py) · [Runtime status](../backend/app/routes/runtime_summary.py) · [Usage counter implementation](../backend/app/services/usage_counters.py)

## Default limits

| Setting | Default |
| --- | --- |
| Upload batch | Up to **5 PDFs**, **50 MiB** combined |
| PDF extraction | **200 pages**, **500,000 extracted characters**, and **512 MiB** worker memory per PDF |
| Embedding chunks | **224 tokens**, with **32 tokens** of overlap |
| Retrieval and context | Base retrieval count of **4** and a **4,000-token** context budget. Comparison and summary paths can select evidence differently. |
| Semantic verification | **8 claims per batch** and at most **24 verification calls** per verification run |
| Request rates | **8 uploads** and **90 asks** per IP per 60 seconds |
| Backend capacity | **4** concurrent limited requests and **64** in-memory vector sessions |
| Stored session indexes | **3 days** of inactivity by default, checked at startup and during hourly sweeps |
| Answer turn | **150-second** turn timeout |

Defaults come from the backend and may vary with deployment settings. [Configuration source](../backend/app/config.py) · [Example environment](../backend/.env.example)

## Quality and performance checks

### Recorded verification

The 2026-12-04 verification passed **151 backend tests** with the Gradio profile and **17 frontend security and behavior tests**. The browser integration exercised PDF ingestion, cited JSON and streaming answers, history, exports, reset, and SPA routes with deterministic provider responses. Browser design checks covered Chromium, WebKit, and Firefox. [Backend checker](../scripts/check_backend.py) · [Frontend checks](../frontend/package.json) · [CI workflow](../.github/workflows/verify.yml)

### Local benchmark snapshot

Measured on Windows with Python 3.12 and an Intel Core i5-12450H on 2026-12-04. Each path was warmed up and timed for 30 iterations. The harness checked baseline and current outputs for equality before timing. BM25 used 1,000 synthetic passages and compared a full scan with the inverted index. Evidence packing used 50 candidates and packed 3,945 tokens into its 4,000-token budget.

| Operation | Baseline mean / p50 / p95 (ms) | Current mean / p50 / p95 (ms) | Baseline mean ÷ current mean |
| --- | ---: | ---: | ---: |
| Tokenizer-aware splitting, fresh vs. cached splitter | 28.128 / 27.594 / 35.132 | 29.114 / 28.508 / 34.408 | 0.97× |
| BM25 ranking, full scan vs. inverted index | 2.840 / 2.857 / 3.023 | 0.249 / 0.242 / 0.329 | 11.41× |
| Evidence packing, repeated formatting vs. budgeted packing | 30.431 / 29.147 / 37.101 | 5.811 / 4.630 / 9.858 | 5.24× |
| Unicode preprocessing, baseline normalization vs. current preprocessing | 1.072 / 1.004 / 1.586 | 0.650 / 0.647 / 0.728 | 1.65× |

The same local run passed **12** citation and factual validation tests, **20** semantic grounding and mode tests, and **9** continuation and streaming tests. Source coverage was **2/2**, **3/3**, **4/4**, and **5/5** with controlled retrieval candidates. These timings and coverage counts describe the synthetic workload. Live generation latency and production retrieval quality require separate measurements. [Chunking](../backend/app/services/chunking.py) · [Hybrid retrieval](../backend/app/services/hybrid_retrieval.py) · [Evidence packing](../backend/app/services/evidence.py) · [Preprocessing](../backend/app/agents/preprocessor.py)

### Provider-backed evaluation

The included evaluators run synthetic cases in Strict to Source and Hybrid Brain. Run them from the repository root with the project backend Python environment and a configured provider. The `--live` flag acknowledges requests to the provider and associated quota use.

| Evaluation | Dataset | Reported metrics |
| --- | --- | --- |
| [Semantic grounding](../scripts/evaluate_grounding.py) | [14 labeled claims](../backend/tests/fixtures/grounding_quality_cases.json) per mode, with 5 supported and 9 unsupported | Supported-claim retention, unsupported-claim rejection, per-case time, and warnings |
| [Claim recovery](../scripts/evaluate_recovery.py) | 7 cases per mode, with 1 supported, 5 recoverable, and 1 irreparable | Supported-claim retention, supported recovery rate, irreparable rejection rate, recorded provider calls, estimated input and output tokens, per-case time, and pending verification |

```sh
python scripts/evaluate_grounding.py --live --output grounding-results.json
python scripts/evaluate_recovery.py --live --mode both --output recovery-results.json
```

Provider-backed accuracy and latency figures have not been published for this revision. Record the selected model, mode, and run date when comparing results.
