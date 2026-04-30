# Celery 任务配置设计

> **文档职责**：定义 Celery 的全局配置参数（超时、重试策略、序列化、并发）以及任务入口层的编写规范；新增 Celery 任务或修改任务行为前必读。
> **适用场景**：新增异步任务时；排查任务超时 / 重试问题时；调整 Worker 并发时；Review `tasks/` 层代码时。
> **目标读者**：负责后端开发和运维的工程师。
> **维护规范**：修改 `celery_app.py` 中的全局参数时同步更新本文档的 §2；新增任务时在 §3 说明其特殊配置（若有）。

---

## §1 架构定位

Celery Worker 是**入口层**的另一种形式（队列触发，区别于 HTTP 触发），与 HTTP 入口层共享 `services/` 和 `repositories/`。

```
tasks/title_gen.py     ← 入口层薄壳：接收 task_id，调用 run_pipeline
services/title_gen.py  ← 应用层：实际 pipeline 逻辑
repositories/          ← 仓储层：DB 读写
```

任务文件只做：参数解析、异步桥接、错误捕获与重试触发，不写业务逻辑。

---

## §2 全局配置参数

配置集中在 `tasks/celery_app.py`：

| 参数 | 值 | 说明 |
|------|-----|------|
| `task_serializer` | `"json"` | 任务参数序列化格式 |
| `result_serializer` | `"json"` | 结果序列化格式 |
| `task_track_started` | `True` | 任务开始时发送 STARTED 状态 |
| `worker_prefetch_multiplier` | `1` | 每个 Worker 预取 1 个任务（AI 任务耗时长，避免囤积） |
| `task_acks_late` | `True` | 任务完成后才 ACK（Worker 崩溃时任务重新入队） |
| `task_soft_time_limit` | `300`（秒） | 软超时：触发 `SoftTimeLimitExceeded` 异常，任务可捕获并重试 |
| `task_time_limit` | `600`（秒） | 硬超时：直接 SIGKILL Worker 进程 |
| `task_max_retries` | `3` | 全局默认最大重试次数 |
| `task_default_retry_delay` | `60`（秒） | 全局默认重试等待时间 |
| `result_expires` | `86400`（秒） | 任务结果保留时间（24 小时） |

### 超时设计逻辑

```
Pipeline 正常耗时：~60–120 秒（含 GPT-4o 风格分析 + DALL-E 生成）
soft_time_limit = 300s  → 5 分钟仍未完成则视为异常，通知任务自行收尾
time_limit      = 600s  → 10 分钟强制终止（防止 Worker 卡死）
```

---

## §3 任务入口层规范

### 3.1 标准写法

```python
@celery_app.task(
    name="app.tasks.{module}.{task_name}",  # 显式命名，避免重构时路由断裂
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
)
def some_task(self, entity_id: str) -> dict:
    try:
        asyncio.run(_run_async(entity_id))
        return {"entity_id": entity_id, "status": "done"}
    except SoftTimeLimitExceeded:
        raise self.retry(countdown=120, exc=SoftTimeLimitExceeded(...))
    except MaxRetriesExceededError:
        return {"entity_id": entity_id, "status": "failed", "reason": "max_retries_exceeded"}
    except Exception as exc:
        raise self.retry(exc=exc)


async def _run_async(entity_id: str) -> None:
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        await SomeService.run(uuid.UUID(entity_id), session_factory)
    finally:
        await engine.dispose()
```

### 3.2 NullPool 要求

Celery Worker 通过 `asyncio.run()` 调用异步代码，每次调用都创建新的事件循环。必须为每次 `asyncio.run()` 创建独立的 engine，并使用 `NullPool`（禁用连接池），防止旧事件循环的连接被新循环复用。

```python
engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
# ... 使用后
await engine.dispose()  # 必须显式释放，放在 finally 块中
```

### 3.3 任务命名约定

`name` 参数格式固定为 `"app.tasks.{模块文件名}.{函数名}"`，与模块路径一致。不使用自动命名（自动命名在代码移动后会产生路由断裂）。

---

## §4 重试策略

| 场景 | 处理方式 |
|------|---------|
| 软超时（`SoftTimeLimitExceeded`） | `self.retry(countdown=120)`，冷却 2 分钟再重试 |
| 其他异常（网络、API 限速等） | `self.retry(exc=exc)`，按 `default_retry_delay` 等待 |
| 超过最大重试次数（`MaxRetriesExceededError`） | 返回 failed 字典；任务状态已由 `run_pipeline` 写入 DB |

**注意**：`self.retry()` 会 raise `Retry` 异常，不需要 `return` 或手动 `raise`——`raise self.retry(...)` 模式是 Celery 的标准写法，可读性更好。

---

## §5 Worker 启动参数

Worker 并发和队列路由在启动命令中配置，不写在 `celery_app.py` 中（保持配置文件专注于任务行为）：

```bash
# 开发：单并发，便于调试
uv run celery -A app.tasks.celery_app worker --loglevel=info --concurrency=1

# 生产：按 CPU 核数设置并发（AI 任务 IO 密集，可适当增大）
celery -A app.tasks.celery_app worker --concurrency=4 --loglevel=warning
```

---

## §6 监控与运维

- 任务结果保留 24 小时（`result_expires=86400`），可通过 Celery CLI 或 Flower 查看
- `task_acks_late=True` 保证 Worker 意外崩溃时任务重新进队，不丢失
- 软超时触发后任务有机会将 DB 状态设为 "failed"（需在 `run_pipeline` 的 `except` 中处理）
