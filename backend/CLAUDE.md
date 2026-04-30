# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> The project-level `CLAUDE.md` at the repo root covers development commands, the pipeline architecture, model gateway, storage, and error response shape. This file adds backend-specific rules that are non-obvious from reading individual files.

## Transaction Boundary Rule

**Repos flush; services commit.** This is the single most critical invariant in the backend.

- All `repositories/` write methods call `await db.flush()` — never `db.commit()`
- All `services/` callers own `await db.commit()` after their repo calls complete
- In `run_pipeline` (Celery), **every state change that SSE polling must see requires an explicit `await db.commit()` immediately after** — because the SSE endpoint opens a separate session and can only read committed data
- In the Celery `except` block: call `await db.commit()` **before** `raise`, or the `"failed"` status update rolls back and is lost

## Error Handling Pattern

Each service module defines its own `AppError` subclass, then raises it directly — the global handler in `main.py` converts it to the standard JSON response:

```python
from app.core.exceptions import AppError

class XxxError(AppError):
    pass

raise XxxError("XXX_REASON_CODE", "Human-readable message", 409)
```

Routes never catch `AppError` subclasses. See `docs/design/基础设施/后端/异常处理设计.md`.

## Route Boilerplate

Dependency declaration order is fixed (path params → pagination → body → db → current_user). Always use `parse_uuid` for UUID path parameters instead of `try: uuid.UUID(...)`. For authenticated list endpoints use `PageParams` + `PagedOut[T]`:

```python
@router.get("", response_model=PagedOut[XxxOut])
async def list_xxx(
    params: Annotated[PageParams, Depends()],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items, total = await XxxService.list(db, current_user.id, params.page_size, params.offset)
    return PagedOut(items=items, total=total, page=params.page, page_size=params.page_size)
```

See `docs/design/基础设施/后端/接口设计规范.md` for the full route template.

## Config Gotcha

`settings.ALLOWED_ORIGINS` is the raw comma-separated string from the env file. Use `settings.allowed_origins` (property) wherever a `list[str]` is needed — the property handles parsing. The three required fields with no defaults are `DATABASE_URL`, `JWT_SECRET`, and `OPENAI_API_KEY`; missing any one causes startup failure with a clear validation error.

## Celery Task Pattern

Every Celery task must:
1. Call `asyncio.run()` to bridge into async code
2. Create a fresh `NullPool` engine inside the async helper (not reuse `AsyncSessionLocal`)
3. Handle `SoftTimeLimitExceeded` by calling `self.retry(countdown=120, ...)`
4. Call `self.retry(exc=exc)` for all other exceptions (max 3 retries, 60s backoff)

The `generate_title_task` in `tasks/title_gen.py` is the canonical example.

## Adding a New Image Model

Edit `adapters/models.yaml` only — no code changes needed unless the vendor requires a custom API handler. If it does, add a `CustomLLM` subclass in `adapters/ai/` following the `DashScopeImageLLM` pattern and register it in `gateway.py`'s `ProviderRegistry.load()`.

## Alembic Migration Notes

`alembic/env.py` automatically converts the `DATABASE_URL` from `postgresql+asyncpg://` to `postgresql+psycopg2://` for the sync Alembic engine — do not set a separate sync URL. After editing any ORM model, always inspect the generated migration file before applying: `autogenerate` occasionally produces false-positive changes for server defaults.

## Design Documents

`docs/design/INDEX.md` is the entry point for all design docs. Read the infra docs before modifying any shared infrastructure module:
- **Transaction management**: `docs/design/基础设施/后端/事务管理规范.md`
- **Config fields reference**: `docs/design/基础设施/后端/配置管理设计.md`
- **Celery timeouts/retry params**: `docs/design/基础设施/后端/Celery任务配置设计.md`
- **Alembic workflow + safety checklist**: `docs/design/基础设施/后端/数据库迁移规范.md`
