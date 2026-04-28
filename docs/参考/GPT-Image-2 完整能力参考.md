# GPT-Image-2 完整能力参考

> **文档职责**：梳理 gpt-image-2 的完整 API 能力，覆盖两条路由、所有参数及关键约束
> **适用场景**：开发前选择 API 路由、查阅参数取值、确认功能边界
> **目标读者**：使用 OpenAI SDK 的 Python/Node 开发者，已了解基本 API 调用
> **维护规范**：OpenAI 更新参数或新增能力时，同步更新对应章节；Token 计费若有变化，优先更新"Token 消耗"节

## 快速决策：选哪条路由

独立图片生成/编辑 → **Images API**（`/images/generations`、`/images/edits`）  
嵌入 Agent 多步流程 → **Responses API**（`/responses`，工具名 `image_generation`）

```mermaid
flowchart TD
    A([任务入口]) --> B{需要多步 Agent 流程？}
    B -->|否| C[Images API]
    B -->|是| D[Responses API]
    C --> E{有参考图？}
    E -->|否| F["images.generate\nText-to-Image"]
    E -->|是| G{需要蒙版？}
    G -->|否| H["images.edit\n风格迁移 / 角色一致性"]
    G -->|是| I["images.edit + mask\nInpainting 局部重绘"]

    classDef entry fill:#4A90D9,color:#fff,stroke:none
    classDef decision fill:#F5A623,color:#fff,stroke:none
    classDef route fill:#7ED321,color:#fff,stroke:none
    classDef method fill:#9B9B9B,color:#fff,stroke:none

    class A entry
    class B,E,G decision
    class C,D route
    class F,H,I method
```

---

## Images API

### 模式一：文字生成图（Text-to-Image）

`client.images.generate(model="gpt-image-2", ...)`

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| `prompt` | 字符串 | 提示词，越详细越好 |
| `size` | `1024x1024` / `1536x1024` / `1024x1536` / `auto` / 自定义 | 自定义约束见"尺寸约束"节 |
| `quality` | `auto`（默认）/ `high` / `medium` / `low` | 影响细节与 token 消耗，见"Token 消耗"节 |
| `n` | `1`–`10` | 单次生成张数 |
| `background` | `auto`（默认）/ `transparent` / `opaque` | `transparent` 须配合 `output_format=png/webp`；实测需 Tier 3+ 账户，普通 Key 返回 400 |
| `output_format` | `png`（默认）/ `webp` / `jpeg` | `jpeg` 不支持透明背景 |
| `response_format` | ❌ 不支持 | gpt-image-2 不接受此参数，默认始终返回 b64_json |
| `moderation` | ❌ 不支持 | API 不接受此参数，会返回 unknown_parameter 错误 |
| `partial_images` | `0`–`3` | 流式返回中间进度帧数，每帧额外计 100 token |
| `user` | 字符串（可选）| 终端用户标识符，用于 OpenAI 滥用检测 |

### 模式二：图片编辑（Image Edit / Inpainting）

`client.images.edit(model="gpt-image-2", ...)`

| 参数 | 说明 |
| --- | --- |
| `image` | 1–16 张参考图，URL 或 base64；可混合多张（风格、角色、产品组合） |
| `mask`（可选）| 蒙版图，**透明区域**为重绘目标；须与 `image` 同尺寸、同格式，且含 alpha 通道 |
| `prompt` | 描述要做的改动 |
| `size` / `quality` / `n` / `background` / `output_format` / `response_format` / `user` | 同上 |

---

## Responses API（嵌入 Agent）

`POST /responses`，在 `tools` 中加入 `{"type": "image_generation"}`，模型自动决定何时调用并将图片结果嵌入对话流。

适用场景：图片生成是多步任务的中间产物（如先搜索资料 → 生成配图 → 汇总输出）。  
不适用场景：只需生成一张图、无需对话上下文时，直接用 Images API 更简洁。

---

## Token 消耗参考

| quality | 1024×1024 | 1024×1536 / 1536×1024 |
| --- | --- | --- |
| `low` | ~272 | ~408 |
| `medium` | ~1056 | ~1584 |
| `high` | ~4160 | ~6240 |
| `auto` | 同 `medium` | 同 `medium` |

`partial_images` 每帧额外 +100 token，与 quality 无关。

---

## 尺寸约束

预设值直接用；自定义 `size` 须同时满足：

- 两边均为 **16 的倍数**
- 最长边 **≤ 3840 px**
- 宽高比 **≤ 3:1**
- 总像素数在 **655,360 – 8,294,400** 之间

---

## 能力速查

| 能力 | 状态 | 备注 |
| --- | --- | --- |
| 纯文生图 | ✅ | Text-to-Image |
| 参考图（风格 / 角色一致性） | ✅ | 最多 16 张混合 |
| Inpainting（蒙版局部重绘） | ✅ | 需含 alpha 通道的蒙版 |
| 透明背景输出 | ✅ | `background=transparent` + png/webp |
| 超高分辨率 | ✅ | 最大约 3840 px 边长 |
| 流式中间帧 | ✅ | `partial_images` 0–3 |
| 批量生成 | ✅ | 单次最多 10 张 |
| 视频帧 / 动态图 | ❌ | — |
| 3D 生成 | ❌ | — |
| 音频 | ❌ | — |

---

## 参考资料

- [GPT Image 2 Model — OpenAI Docs](https://developers.openai.com/api/docs/models/gpt-image-2)
- [Image generation guide — OpenAI](https://developers.openai.com/api/docs/guides/image-generation)
- [Create image — API Reference](https://developers.openai.com/api/reference/resources/images/methods/generate)
- [Create image edit — API Reference](https://developers.openai.com/api/reference/python/resources/images/methods/edit)
- [GPT Image API — OpenAI Help](https://help.openai.com/en/articles/11128753-gpt-image-api)
