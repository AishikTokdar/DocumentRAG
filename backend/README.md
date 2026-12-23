---
title: DocumentRAG Backend
emoji: 📄
colorFrom: gray
colorTo: yellow
sdk: gradio
sdk_version: 6.34.0
python_version: "3.12"
app_file: app.py
pinned: false
---

# DocumentRAG backend

## Hugging Face Spaces

Prepare the Gradio Space upload from the repository root.

```sh
python scripts/prepare_huggingface.py --output dist/huggingface
```

Upload the generated folder’s contents to the Space root. Use a fresh output directory for each export. Spaces reads the SDK settings above and installs `requirements.txt` automatically. Gradio comes from `sdk_version`, and the builder supplies its own `spaces` package. Use `requirements-gradio.txt` for a local Gradio install.

Set `GOOGLE_API_KEY`, `GROQ_API_KEY`, or `OPENROUTER_API_KEY` in Space Secrets. Set `CORS_ORIGINS` to the exact origin of the separately hosted React frontend. The Space hostname is accepted automatically. After startup, open `/` for usage totals and provider status, `/health` for API health, and `/docs` for the API reference.

On Hugging Face Spaces, the entrypoint checks the local OCR cache at startup and downloads OCRia Nano 1.5.2 if needed. Review the [model license](https://developers.llamaindex.ai/liteparse/guides/ocria-nano/#license) before deploying. Set the Space variable `PDF_OCR_ENABLED=false` to skip the download and use only selectable text. If the download fails, the API still starts and logs a warning. Restart the Space to retry.

## Models

Gemini 4 Hydrogen (`gemini-4-hydrogen`) is the default. Use a Gemini Free Tier project for `GOOGLE_API_KEY`. To update an existing Space with an explicit default, set `DEFAULT_PROVIDER=gemini` and `DEFAULT_MODEL=gemini-4-hydrogen` or clear both overrides. [Gemini API pricing](https://aistudio.google.com/docs/pricing#gemini-4-hydrogen)

The December 2026 update added Gemini 4 Hydrogen and the OpenRouter free variants of Nemotron 3 Ultra, Gemma 4 26B A4B, and ERNIE 5.5 Flash Preview. The backend uses `langchain-core` and `langchain-openai` 1.8.5. Gemini 3 and 4 chat requests use low reasoning effort and omit temperature for API compatibility. [Supported models](app/model_catalog.json)

## Dependency profiles

| Profile | Use |
| --- | --- |
| [`requirements.txt`](requirements.txt) | Hosted Gradio Space requirements. Pins Pydantic 2.12.5 for Gradio’s MCP extra. |
| [`requirements-gradio.txt`](requirements-gradio.txt) | Standalone local Gradio development. Installs Gradio and Spaces explicitly. |
| [`requirements-api.txt`](requirements-api.txt) | API-only containers. |
| [`requirements-dev.txt`](requirements-dev.txt) | Local API development and checks. |

Use a separate Python environment for each profile. One API worker owns the session state, and the default embeddings run on CPU.

## Session storage

Restart recovery requires persistent storage. The service expires idle indexes at startup and during hourly sweeps using `FAISS_SESSION_MAX_AGE_DAYS` (three days by default). Users can also delete indexed documents from the workspace.

Set `PERSIST_DOCUMENT_INDEXES=false` to keep new indexes in memory. The setting leaves older indexes subject to the existing retention policy.

API clients can send the `corpus_id` from `/upload` or `/status` with either chat request. If another tab or client replaced the documents, the API returns HTTP 409 and the client can refresh the workspace.

### Private multi-user hosting

Place the application behind an authenticating gateway. Set `WORKSPACE_GATEWAY_SECRET` to a stable random secret of at least 32 characters. Have the gateway strip any client-provided `X-DocumentRAG-User` and `X-DocumentRAG-Gateway-Secret` headers on every request. After authentication, inject the account's stable identifier as `X-DocumentRAG-User` and the shared secret as `X-DocumentRAG-Gateway-Secret`. Route document API and Gradio traffic through the gateway over a private connection. The backend binds each document session to the authenticated account. Enabling this mode or changing the secret creates a separate namespace for document indexes. Existing indexes remain subject to retention.

The web workspace disables browser conversation archives in gateway mode. Configure the gateway to redirect after logout and use same-origin routes for the web app and API.

### Application moderation

Set `MODERATION_URL` to a moderation service listening at `127.0.0.1` or `[::1]` in the same network namespace as the backend. DocumentRAG sends a JSON POST with `stage` (`question` or `answer`), `text`, and optional source labels and excerpts. The service returns a JSON object with a boolean `allowed`. A denial produces a refusal. A timeout, service error, or invalid result withholds the response and surfaces an availability error. JSON chat, live progress, and Gradio share this check. The operator supplies the moderation service and its policy.

Limit outbound AI processing with `ALLOWED_AI_PROVIDERS`. For example, `ALLOWED_AI_PROVIDERS=gemini` restricts generation, verification, and optional remote embeddings to Gemini, even when other credentials are present.
