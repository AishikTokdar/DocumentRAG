# DocumentRAG

DocumentRAG is a retrieval-augmented generation (RAG) workspace for reading and comparing PDFs. Upload up to five searchable PDFs (50 MiB total), ask questions across them, and inspect the page-level evidence behind each answer. It is designed for work like comparing policy clauses, extracting requirements, and tracing a summary back to its sources.

- **Ask and compare.** Get streamed answers and structured comparison tables. **Strict to Source** answers from the uploaded PDFs.
- **Check and export.** Inspect cited excerpts and export the conversation as Markdown, text, or PDF.

Scanned PDFs need an OCR text layer.

## How it works

```mermaid
flowchart LR
    Browser["React workspace"] -->|"PDF upload or question"| API["FastAPI"]
    API -->|"Extract, chunk, and index"| Store["Session index · FAISS and BM25"]
    Store -->|"Ranked passages with page numbers"| Pipeline["Seven-stage answer pipeline"]
    API -->|"Question and knowledge mode"| Pipeline
    Pipeline -->|"Question and selected excerpts"| Provider["Configured chat provider"]
    Provider -->|"Draft and verification results"| Pipeline
    Pipeline -->|"Checked answer and citations"| Browser
```

The backend finds relevant passages using both meaning and exact terms. This helps it find a clause by number, for example, even when nearby clauses discuss the same topic. It checks the draft against the retrieved evidence and returns the answer with links to the supporting pages.

- [Architecture and API](docs/architecture.md#system-architecture) covers processing, the seven-stage pipeline, answer delivery, and session state.
- [Project metrics and evaluation](docs/metrics.md) covers runtime counters, configured limits, and reproducible checks.

## Quick start

Clone this repository or download its source, then open the project folder. Use Python 3.12 and Node.js 24. Create the backend environment and copy the example configuration from the repository root.

**Windows (PowerShell)**

```powershell
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
if (-not (Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
```

Set `GOOGLE_API_KEY` in `backend/.env`, then start the API. [Create a Gemini API key](https://aistudio.google.com/apikey)

```powershell
backend/.venv/Scripts/python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

**macOS and Linux**

```sh
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements-dev.txt
test -f backend/.env || cp backend/.env.example backend/.env
```

Set `GOOGLE_API_KEY` in `backend/.env`, then run `backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000`.

From the repository root in a second terminal, start the frontend.

```powershell
npm ci
npm --prefix frontend run dev
```

Open the [workspace](http://localhost:5173/chat). If the frontend cannot connect, first check [API health](http://127.0.0.1:8000/health). The first upload may need to download the local embedding model.

## Using DocumentRAG

1. Upload searchable PDFs and ask a specific question. For example, upload two policies and ask “Compare the notice periods, renewal terms, and exceptions. Use one column per policy and cite each finding.”
2. Use **Strict to Source** for document-only answers. Choose **Hybrid Brain** in **Answer preferences** to allow labeled background knowledge.
3. Open a citation to inspect its filename, page, and excerpt. Use **Export Chat** to keep a copy or **Remove documents and start again** to reset the session.

The app’s **About** page includes help with uploads, answers, and troubleshooting. If an upload has no readable text, try a searchable copy. If the API is reachable but answers fail, check the provider key and quota. For integrations, see the [interactive API reference](http://127.0.0.1:8000/docs).

## Models and data

**Gemini 4 Hydrogen** (`gemini-4-hydrogen`) is the default. Google offers free Standard input and output on eligible Free Tier projects. Set `GROQ_API_KEY` or `OPENROUTER_API_KEY` to enable additional models. Optional cross-provider failover requires `ALLOW_CROSS_PROVIDER_FAILOVER=true`. Provider quotas apply. [Gemini pricing](https://aistudio.google.com/docs/pricing#gemini-4-hydrogen) · [Supported models](backend/app/model_catalog.json)

If a deployment pins an older default, set `DEFAULT_PROVIDER=gemini` and `DEFAULT_MODEL=gemini-4-hydrogen`, or remove both overrides. Recent LLM upgrades are documented in the [backend README](backend/README.md).

PDF retrieval and embeddings run locally by default. The selected chat provider receives the question and relevant excerpts for generation and evidence verification. With cross-provider failover enabled, another configured provider may receive those inputs. Live answer progress shows status updates until the final answer is ready. Telemetry is off by default. Keep provider-specific keys in backend environment variables or deployment secrets.

## Deployment

| Platform | Setup |
| --- | --- |
| Docker Compose | Configure `backend/.env`, run `docker compose --env-file backend/.env up --build`, and open `http://localhost:5173`. |
| Single container | Run `docker build -t documentrag .` and `docker run --rm --env-file backend/.env -p 127.0.0.1:8000:8000 documentrag`. The [Dockerfile](Dockerfile) bundles the frontend and API at `http://127.0.0.1:8000`. |
| Hosted | Deploy the [backend to Hugging Face Spaces](backend/README.md) and the [frontend to Cloudflare Pages or Vercel](frontend/README.md). |

Use one API worker and one backend instance for session state. Set `ALLOWED_HOSTS` and `CORS_ORIGINS` for your deployment, and set `TRUSTED_PROXY_IPS` when running behind a trusted proxy.

After deployment, open `/api-status` on the frontend and check that the backend is reachable and at least one provider is ready. Then upload a small PDF in `/chat`, ask a question, and open a citation. That verifies generation with your actual provider key.

## Project metrics

Open **API status** (`/api-status`) to see the backend connection, provider readiness, default model, and cumulative counts of successful upload requests and completed answers. Each successful batch counts as one upload request. See the [metrics reference](docs/metrics.md#runtime-metrics) for field definitions, [default limits](docs/metrics.md#default-limits), and [quality and performance checks](docs/metrics.md#quality-and-performance-checks).

## Development checks

```powershell
npm run check
npm run build
py -3.12 scripts/sync_model_catalog.py --check
py -3.12 scripts/sync_deployment_profiles.py --check
```

## License

[MIT](LICENSE)
