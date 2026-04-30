# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development Commands

All services are managed through a single script from the project root:

```bash
./scripts/dev.sh start          # start all services (backend, celery, frontend)
./scripts/dev.sh stop           # stop all services
./scripts/dev.sh restart        # restart all services
./scripts/dev.sh status         # show status + URLs
./scripts/dev.sh logs backend   # tail logs for a specific service
```

**Prerequisites**: PostgreSQL and Redis must be running via `docker-compose` before starting application services.

**Backend** (run from `backend/`):
```bash
uv run uvicorn app.main:app --reload --port 8000   # API server
uv run celery -A app.tasks.celery_app worker --loglevel=info  # task worker
uv run alembic upgrade head                         # apply migrations
uv run alembic revision --autogenerate -m "desc"   # generate migration
uv add <package>                                    # add dependency
```

**Frontend** (run from `frontend/`):
```bash
npm run dev      # dev server on port 5173
npm run build    # production build
npm run lint     # ESLint
```

**Environment**: `.env.dev` at project root is loaded first; `.env.local` overrides it. Required keys: `OPENAI_API_KEY`, `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET`. Optional: `DASHSCOPE_API_KEY`, `OPENAI_BASE_URL`.

## Architecture

### Request Flow

User submits a batch → `POST /api/v1/title-gen/batches` creates one `Task` + `TitleGenJob` record per language → Celery task dispatched → 4-step pipeline runs in worker → frontend subscribes to `GET /api/v1/title-gen/jobs/{task_id}/stream` (SSE) and receives results as they complete.

### Backend Layers

```
api/v1/        Entry layer — HTTP routing, request validation, Celery dispatch
tasks/         Entry layer — Celery task shells (thin wrappers that call services/)
services/      Application layer — pipeline orchestration, business rules
repositories/  Data access layer — all DB queries; no business logic
adapters/      Infrastructure layer — AI gateway, image processing, file storage
core/          Infrastructure layer — DB engine, config, JWT, DI deps
models/        Shared — SQLAlchemy ORM (Task, TitleGenJob, TitleGenResult, Upload, User)
schemas/       Shared — Pydantic request/response shapes
```

### Pipeline (`services/title_gen_service.py:run_pipeline`)

1. **Style probe** — GPT-4o analyzes the style image, returns a text description of letterform style
2. **Image generation** — `adapters/ai/gateway.generate_image()` calls the configured model via LiteLLM; passes `background="transparent"` for `native_transparency` models (gpt-image-1), skipping step 3 for those
3. **Background removal** — chroma-key removal of the green-screen (`#00FF00`) background → transparent PNG
4. **Composite** — if a poster image was provided, overlays the transparent title onto it → JPEG

### Model Gateway (`adapters/ai/`)

All image generation goes through `generate_image(model_id, prompt, **params) → list[bytes]`. Models are declared in `adapters/models.yaml` with a `litellm_model` routing key and `capabilities.native_transparency` flag. `ProviderRegistry` loads at module import time and registers DashScope's `CustomLLM` handler into `litellm.custom_provider_map`. To add a model: update `models.yaml` only. To add a vendor requiring a custom API: add a `CustomLLM` subclass in `adapters/ai/` and register it in `gateway.py`.

### Frontend Layers

```
pages/       Page layer — route components, no direct API calls
components/  Component layer — UI; no global state, no direct API calls
store/       State layer (Zustand) — authStore, titleGenStore; no direct HTTP
services/    Service layer — all axios calls
lib/         Infrastructure — axios instance with JWT interceptor, SSE parser
types/       Shared — TypeScript interfaces mirroring backend schemas/
```

### Key Frontend Patterns

- **SSE**: uses `fetch` + `ReadableStream` (`lib/sse.ts`), not native `EventSource`, because `EventSource` cannot send `Authorization` headers. The stream emits `status_change`, `result_ready`, `task_done`, `task_failed` events.
- **Auth**: `accessToken` lives in Zustand memory only (1h TTL); `refresh_token` in `localStorage` (7d). The axios interceptor in `lib/axios.ts` handles 401 → refresh → retry automatically.
- **Image display**: use `<AuthImage>` (`components/common/AuthImage.tsx`) instead of `<img>` for result images — the download endpoint requires `Authorization` header, so AuthImage fetches with Bearer token and creates a blob URL.
- **Type contract**: `types/index.ts` mirrors backend `schemas/`. When backend Pydantic schemas change, update frontend types manually.

### Celery / Asyncio

Celery workers call async code via `asyncio.run()`. Each task creates a fresh `NullPool` SQLAlchemy engine to avoid event loop conflicts with the default connection pool. The session factory is passed into `run_pipeline()` rather than using the global `AsyncSessionLocal`.

### Storage

Files are stored on the local filesystem under `STORAGE_PATH`. The DB stores relative paths only (`uploads/<uuid>.ext`, `outputs/<uuid>_suffix.ext`). `StorageService` (`adapters/storage.py`) is the only place that resolves absolute paths.

### Error Response Shape

All errors follow: `{"code": "MODULE_REASON", "message": "...", "details": {}}`. Error code prefixes: `AUTH_`, `UPLOAD_`, `TITLE_GEN_`, `TASK_`, `LANG_`, `MODEL_`.
