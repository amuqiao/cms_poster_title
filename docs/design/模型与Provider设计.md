> **文档职责**：定义多厂商 AI 图像模型的接入抽象、可用模型列表 API 与配置驱动机制。
> **适用场景**：新增厂商或模型时、上层业务切换模型出错排查时、Phase 4 对外开放模型列表时查阅。
> **目标读者**：负责 Provider 层与模型接入的后端工程师，熟悉 LiteLLM 和火山引擎 SDK。
> **维护规范**：新增 / 下线模型必须同步更新配置文件、本文档与 §5 接口返回值；厂商 API 契约变更须在对应 Provider 实现中隔离，不影响上层。

---

## 1. 问题定义

平台需要同时接入三家 AI 图像厂商，它们的 SDK 和调用契约不一致：

- **OpenAI**（DALL-E 3、GPT-4o）：LiteLLM 统一封装
- **Google**（Gemini 2.5 Flash Image 系列）：LiteLLM 统一封装
- **火山引擎**（Seedream、即梦、SeedEdit）：LiteLLM **不支持**，需用 volcengine SDK 独立封装

**当前痛点**：如果上层业务直接调用 LiteLLM 或 volcengine SDK，切换模型需要改业务代码，违背"开闭原则"。

**约束**：
- 上层业务（`GenerationService`）只看到统一的 `ImageProvider` 接口
- 添加新模型 / 新厂商不应修改上层业务
- 模型列表对前端可见，供用户在页面选择

---

## 2. 目标与非目标

### 目标

- 统一 `ImageProvider` 抽象接口
- 双路径实现：`LiteLLMImageProvider`（OpenAI + Google）、`VolcengineImageProvider`（火山引擎全系）
- 模型注册机制：配置文件驱动（非 DB），启动时加载
- `GET /api/v1/models` 对外暴露可用模型列表
- 前端按 `vendor + id` 选择具体模型

### 非目标

- ❌ 自动选择"最优"模型（由用户手动选择）
- ❌ 多厂商负载均衡、降级切换（Phase 4 评估）
- ❌ 模型可用性主动探活（Phase 3 评估）
- ❌ 模型定价 / 配额管理
- ❌ 模型微调 / 训练接入
- ❌ 模型列表动态上下线（重启生效即可，Phase 1 内部工具可接受）

---

## 3. 方案设计

### 3.1 Provider 抽象类图

```mermaid
classDiagram
    class ImageProvider {
        <<abstract>>
        +model_id: str
        +vendor: str
        +generate(prompt, **kwargs) list[bytes]
        +supports(task_type) bool
    }

    class LiteLLMImageProvider {
        -model_id
        +generate(prompt, **kwargs)
        +supports(task_type)
    }

    class VolcengineImageProvider {
        -model_id
        -sdk_client
        +generate(prompt, **kwargs)
        +supports(task_type)
    }

    class ProviderRegistry {
        -_providers: dict[str, ImageProvider]
        +register(provider)
        +get(model_id) ImageProvider
        +list_available() list[ImageProvider]
    }

    ImageProvider <|-- LiteLLMImageProvider
    ImageProvider <|-- VolcengineImageProvider
    ProviderRegistry --> ImageProvider: 持有
```

### 3.2 配置驱动的模型注册

在 `adapters/ai/models.yaml`（或 Python 配置模块）中声明启用的模型：

```yaml
models:
  - id: dall-e-3
    vendor: openai
    provider: litellm
    display_name: DALL-E 3
    task_types: [text_to_image]
    enabled: true

  - id: gemini-2.5-flash-image
    vendor: google
    provider: litellm
    display_name: Gemini 2.5 Flash Image
    task_types: [text_to_image, image_edit, image_understanding]
    enabled: true

  - id: seedream-4.5
    vendor: volcengine
    provider: volcengine
    display_name: Seedream 4.5
    task_types: [text_to_image]
    enabled: true

  - id: jiemeng-3.1
    vendor: volcengine
    provider: volcengine
    display_name: 即梦 AI 3.1
    task_types: [text_to_image, image_to_image]
    enabled: true

  - id: seededit-3.0
    vendor: volcengine
    provider: volcengine
    display_name: SeedEdit 3.0
    task_types: [image_edit]
    enabled: false
```

**加载时机**：FastAPI 启动时 `ProviderRegistry.load_from_config()`，Celery Worker 启动时同样加载。

### 3.3 generate() 统一契约

```python
async def generate(
    self,
    prompt: str,
    batch_size: int = 1,
    reference_images: list[bytes] | None = None,  # 样式图 + 可选海报图
    extra_params: dict | None = None,
) -> list[bytes]:
    """返回 N 张 PNG 字节流，N == batch_size"""
```

- **LiteLLMImageProvider**：内部调用 `litellm.image_generation()`，将 `reference_images` 按 base64 编码塞入 `messages`
- **VolcengineImageProvider**：内部调用 volcengine SDK，将参数映射到厂商具体字段

上层业务代码示例：

```python
provider = provider_registry.get(generation.model)
if not provider:
    raise ModelNotAvailableError(generation.model)
images = await provider.generate(
    prompt=generation.assembled_prompt,
    batch_size=generation.batch_size,
    reference_images=[style_bytes, poster_bytes] if poster_bytes else [style_bytes],
)
```

### 3.4 关键决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 模型信息存储 | 配置文件（YAML / Python dict）| Phase 1 模型数量少、变更频率低，DB 过度设计 |
| 抽象层级 | `ImageProvider` 按模型实例化 | 同厂商不同模型参数可能不同（batch 支持、尺寸限制），按模型隔离最清晰 |
| 调用签名 | 统一 `generate(prompt, batch_size, reference_images, extra_params)` | 抹平厂商差异，`extra_params` 作为逃生口 |
| 注册机制 | 单例 `ProviderRegistry` | 启动加载一次，运行时只读；不支持热更新 |
| 错误处理 | Provider 内部捕获厂商异常，统一抛 `ModelAPIError` | 上层业务与厂商解耦，错误码统一 |
| API Key 注入 | 从环境变量读，Provider 构造时注入 | 遵循架构文档 §12 配置规范 |

### 3.5 与其他模块的边界

- **对图像生成任务模块**：仅暴露 `ProviderRegistry.get(model_id)` 获取实例，调用 `.generate()`
- **对前端**：通过 `GET /api/v1/models` 返回启用列表
- **对配置层**：`OPENAI_API_KEY` / `GOOGLE_API_KEY` / `VOLC_ACCESS_KEY` / `VOLC_SECRET_KEY` 由环境变量注入

---

## 4. 数据模型

无数据库表。模型信息由配置文件驱动，运行时仅在内存中持有 `ProviderRegistry` 单例。

**理由**：Phase 1 模型数量少（5 个以内），变更频率低（每次上线新模型需要代码适配），不值得引入 DB 表。

---

## 5. 接口规范

### GET /api/v1/models

| 项 | 值 |
|----|----|
| 认证 | `Authorization: Bearer <access_token>` |

**响应 200**
```json
{
  "models": [
    {
      "id": "dall-e-3",
      "vendor": "openai",
      "display_name": "DALL-E 3",
      "task_types": ["text_to_image"]
    },
    {
      "id": "gemini-2.5-flash-image",
      "vendor": "google",
      "display_name": "Gemini 2.5 Flash Image",
      "task_types": ["text_to_image", "image_edit", "image_understanding"]
    },
    {
      "id": "seedream-4.5",
      "vendor": "volcengine",
      "display_name": "Seedream 4.5",
      "task_types": ["text_to_image"]
    },
    {
      "id": "jiemeng-3.1",
      "vendor": "volcengine",
      "display_name": "即梦 AI 3.1",
      "task_types": ["text_to_image", "image_to_image"]
    }
  ]
}
```

**行为**：仅返回 `enabled=true` 的模型；响应应设置 HTTP Cache 头（如 `Cache-Control: max-age=300`），前端可缓存 5 分钟。

**错误码**

| HTTP | code | 场景 |
|------|------|------|
| 401 | `AUTH_TOKEN_INVALID` | Token 缺失或无效 |

---

## 6. 备选方案

| 方案 | 否决理由 | 可能切换场景 |
|------|---------|-------------|
| 纯 LiteLLM 统一所有厂商 | LiteLLM 不支持火山引擎，无法覆盖 | 若 LiteLLM 未来新增火山引擎支持，可重构为纯 LiteLLM 路径 |
| 所有厂商独立封装，不用 LiteLLM | 浪费 LiteLLM 已做好的 OpenAI / Google 封装，重复造轮子 | 无切换场景，已否决 |
| 模型信息存 DB | Phase 1 数据量小、变更频率低，DB 过度设计；且运行时加载后仍需缓存 | 若后期需要非技术人员管理模型（上下线 / 重命名），可引入 |
| 每次请求动态选 Provider（Service Locator） | 增加复杂度，Provider 实例本应启动时初始化一次 | 无切换场景，已否决 |
| 支持模型热加载（监听配置文件变化） | Phase 1 重启成本低，不值得 | 生产环境若重启影响用户体验时引入 |

---

## 7. 待定事项

- ⏳ **模型可用性探活**：启动时是否做健康检查（发个小请求验证 API Key 有效）？**决策时机**：Phase 3 批量生成稳定后，若出现过"API Key 失效但未告警"事件再评估。
- ⏳ **模型降级策略**：首选模型失败时是否自动切备用模型？**决策时机**：Phase 4 对外 API 化时评估 SLA 要求。
- ⏳ **`extra_params` 的字段规范**：是否要为每个厂商定义白名单，防止上层传入无效参数？**决策时机**：首次出现因参数错误导致用户困惑时补规则。
