# bg_remove.py 代码讲解

> **文档职责**：逐层拆解 `scripts/bg_remove.py` 的核心算法，重点讲透 `ChromaKeyStep`、`AutoChromaKeyStep`、`SpillSuppressStep` 的数学原理与参数含义。
> **适用场景**：第一次读这份脚本、想搞清楚「某个参数改大/改小会有什么效果」时翻阅。
> **目标读者**：会写 Python，没做过图像处理，知道 numpy 数组是什么。
> **维护规范**：Step 类新增参数时在对应章节补充参数说明；`sample_bg_color` / `spill_suppress` 函数逻辑改动时同步更新§二、§四的公式推导；`call_one` 执行顺序调整时更新§五流水线图。

---

## 一、图像在代码里长什么样

读脚本之前，先建立一个基础心智模型。

一张 PNG 在 numpy 里是一个三维数组，形状是 `(H, W, 4)`：
- `H`：高度（像素行数）
- `W`：宽度（像素列数）
- `4`：每个像素有四个通道，分别是 R、G、B、A

```python
arr = np.array(Image.open("foo.png").convert("RGBA"), dtype=np.float32)
arr.shape   # → (1024, 768, 4)

# 取左上角第一个像素
arr[0, 0]   # → [R, G, B, A]，每个值在 0～255 之间

# 取所有像素的 A 通道（alpha = 透明度）
alpha = arr[..., 3]   # shape: (H, W)
# alpha=0   → 完全透明（背景应该达到这个状态）
# alpha=255 → 完全不透明（文字主体应该达到这个状态）
```

**抠图的本质**：把背景像素的 alpha 改成 0，把前景像素的 alpha 改成 255，把介于两者之间的边缘像素 alpha 设成合理的中间值，产生平滑过渡。

---

## 二、ChromaKeyStep——手动色键抠图

### 2.1 核心问题

色键抠图（Chroma Key）的核心问题是：**一个像素到底是背景还是前景？**

答案通过「这个像素的颜色离背景色有多远」来判断。距离越近，越像背景，越应该透明。

### 2.2 颜色距离公式

颜色可以看作三维空间里的一个点 `(R, G, B)`。两个颜色之间的距离就是普通的三维欧氏距离：

```
distance = √[ (R - R_key)² + (G - G_key)² + (B - B_key)² ]
```

其中 `(R_key, G_key, B_key)` 是你指定的背景颜色（`chroma_key_color`）。

代码实现：

```python
# arr 是 RGBA 数组，shape (H, W, 4)
diff = np.sqrt(
    (arr[..., 0] - key_color[0]) ** 2   # R 分量差
    + (arr[..., 1] - key_color[1]) ** 2 # G 分量差
    + (arr[..., 2] - key_color[2]) ** 2 # B 分量差
)
# diff 的 shape 是 (H, W)，每个像素一个距离值
```

### 2.3 距离如何变成 alpha

有了距离之后，用两个阈值把它分成三段：

```
distance ≤ threshold_low   → alpha = 0   （纯背景，完全透明）
distance ≥ threshold_high  → alpha = 255 （纯前景，完全不透明）
两者之间                    → alpha 线性插值（边缘过渡区）
```

可视化：

```
alpha
255 |                      ┌─────────────────
    |                     /
    |                    /
  0 |──────────────────/
    ────────────────────────────────── distance
    0    threshold_low  threshold_high
```

代码实现：

```python
span = max(threshold_high - threshold_low, 1)
alpha = np.clip((diff - threshold_low) / span * 255, 0, 255).astype(np.uint8)
```

`np.clip(..., 0, 255)` 保证 alpha 不会小于 0 或超过 255；即使 `diff < threshold_low`（距离很小，纯背景），clip 会把负数截断为 0；`diff > threshold_high`（距离很大，纯前景），超过 255 的值截断为 255。

### 2.4 参数说明

| 参数 | 类型 | 含义 |
|---|---|---|
| `chroma_key_color` | `(int, int, int)` | 背景色的 RGB 值，必须与生成时使用的背景色一致 |
| `threshold_low` | `int` | 低于此距离的像素完全透明；调小会让更多像素被当背景去掉 |
| `threshold_high` | `int` | 超过此距离的像素完全不透明；调小会收紧过渡区、减少绿色溢出面积 |

**threshold_low 和 threshold_high 的关系**：它们定义了过渡区的宽度。

- `threshold_high - threshold_low = 5`：过渡区很窄，边缘硬朗，可能有锯齿
- `threshold_high - threshold_low = 40`：过渡区较宽，边缘柔和，但绿色溢出面积也更大

### 2.5 ChromaKeyStep 的局限

`ChromaKeyStep` 要求你手动指定准确的背景色。但 gpt-image-2 生成绿幕时存在轻微颜色噪声——你要求纯绿 `(0, 255, 0)`，它实际给的是 `(24, 241, 19)` 左右。这个偏差会导致背景像素的 distance 不为 0，从而 alpha 不为 0，叠到海报上就是灰色脏底。

这正是 `AutoChromaKeyStep` 要解决的问题。

---

## 三、AutoChromaKeyStep——自动采样背景色

### 3.1 设计思路

`AutoChromaKeyStep` 是 `ChromaKeyStep` 的自动化版本。用户不需要指定 `chroma_key_color` 和 `threshold_low`，程序自动从图片里推算这两个值。

推算依据：**图片四个角落是最可靠的纯背景区域**——AI 生成的标题图，文字内容总在画面中央，四角几乎必然是干净的背景色。

### 3.2 sample_bg_color 函数详解

```python
def sample_bg_color(data: bytes, corner_n: int = 10):
    arr = np.array(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.float32)
    h, w = arr.shape[:2]
    n = min(corner_n, h, w)

    # 从四个角各取 n×n 的像素块
    patches = [arr[:n, :n], arr[:n, -n:], arr[-n:, :n], arr[-n:, -n:]]
    #          左上角        右上角          左下角          右下角

    # 把四块拼成一个一维的像素列表（每个像素是 RGB 三元组）
    samples = np.concatenate([p.reshape(-1, 3) for p in patches])
    # samples.shape → (4 × n × n, 3)

    # 推算背景色：所有采样像素的均值
    mean = samples.mean(axis=0)   # shape: (3,)，即 [R均值, G均值, B均值]

    # 推算 threshold_low：每个采样像素到均值的距离
    dists = np.sqrt(((samples - mean) ** 2).sum(axis=1))
    # dists.shape → (4×n×n,)，每个采样像素一个距离值

    # 取最大距离 + 5px 缓冲，保证所有角点像素都能被完全透明化
    threshold_low = int(dists.max()) + 5

    key = (int(round(mean[0])), int(round(mean[1])), int(round(mean[2])))
    return key, threshold_low
```

**关键推导：为什么是 `dists.max() + 5`？**

我们希望所有四角采样像素（已知是背景）的 alpha 都等于 0。alpha=0 的条件是 `distance ≤ threshold_low`。所以 `threshold_low` 至少要比所有采样像素的距离都大。取最大距离再加 5 作为安全缓冲，就能保证这一点。

### 3.3 threshold_high 的推算

```python
# call_one 函数里的调用方式
key_color, auto_low = sample_bg_color(data, step.corner_n)
data = chroma_key_remove(data, key_color, auto_low, auto_low + step.transition_span)
```

`threshold_high = auto_low + transition_span`。用户只需指定过渡区的宽度，其余两个值全部自动推算。

### 3.4 参数说明

| 参数 | 类型 | 默认值 | 含义 |
|---|---|---|---|
| `transition_span` | `int` | 必填 | 过渡区宽度，等于 threshold_high - threshold_low，单位是颜色距离 |
| `corner_n` | `int` | `10` | 每角采样 n×n 像素块；四角有内容时调大，图片本身很小时调小 |

**transition_span 调参指南：**

| 值 | 边缘效果 | 适用场景 |
|---|---|---|
| 10～15 | 硬边，有锯齿感 | 文字字形非常简单、无装饰 |
| **20～30** | 柔和，推荐范围 | **大多数 AI 生成标题图** |
| 35～45 | 很柔和，绿色溢出面积更大 | 文字带光晕、阴影等半透明效果 |

---

## 四、SpillSuppressStep——绿色溢出抑制

### 4.1 什么是绿色溢出（Spill）

色键抠图只修改了 alpha 通道，没有修改 RGB 通道。文字边缘的半透明像素（过渡区）在 RGB 上仍然带有绿色分量——因为这些像素本来就在绿色背景里，像素值混有背景的绿色。

这个残留绿色叫做**绿色溢出（green spill）**。在纯白背景预览时看不出来，但叠到有内容的海报上，文字边缘会出现明显的绿边。

### 4.2 算法逻辑

触发条件：一个像素的绿色通道同时超过红色和蓝色通道的 `green_ratio` 倍，就认为它是绿色偏色像素。

```python
edge_mask = (arr[..., 3] > 0) & (arr[..., 3] < 255)    # 半透明边缘像素
opaque_green_mask = (                                     # 全不透明但绿色偏高
    (arr[..., 3] == 255)
    & (arr[..., 1] > arr[..., 0] * green_ratio)          # G > R × ratio
    & (arr[..., 1] > arr[..., 2] * green_ratio)          # G > B × ratio
)
mask = edge_mask | opaque_green_mask
```

修复方式：把 G 通道压低到 R 和 B 的均值：

```python
arr[mask, 1] = np.minimum(arr[mask, 1], (arr[mask, 0] + arr[mask, 2]) / 2)
```

`np.minimum` 是逐元素取较小值——如果原来的 G 已经低于 `(R+B)/2`（说明本来就不是绿色偏色），就不动它；只有 G 明显偏高时才压低。这样不会误伤前景里本来就带绿色调的内容（比如绿色文字）。

### 4.3 为什么分两类 mask

`edge_mask`（半透明，alpha 在 0 和 255 之间）：这是过渡区像素，alpha 小代表颜色里绿背景成分多，必须处理。

`opaque_green_mask`（alpha=255 但绿色偏高）：这类像素在色键时被判为「完全不透明前景」，但实际上紧贴背景边缘，RGB 上仍然混有绿色分量。只有 alpha 没有被修改，RGB 却是绿色偏色的，也需要处理。

### 4.4 参数说明

| 参数 | 类型 | 含义 |
|---|---|---|
| `green_ratio` | `float` | 触发阈值，G > R×ratio 且 G > B×ratio 才修复 |

**green_ratio 调参指南：**

| 值 | 强度 | 风险 |
|---|---|---|
| 1.3 | 保守，只处理非常明显的绿偏 | 可能残留轻微绿边 |
| **1.05（推荐）** | 中等，覆盖大多数边缘绿偏 | **无明显副作用** |
| < 1.0 | 激进，几乎所有绿分量都会被压 | 可能误伤前景中本来就带绿色调的内容 |

---

## 五、处理流水线

三个 Step 在 `call_one` 函数里按顺序执行，前一步的输出是下一步的输入：

```mermaid
flowchart LR
    subgraph 输入["输入"]
        A["绿幕 PNG\n(bytes)"]
    end
    subgraph step1["Step 1: AutoChromaKeyStep"]
        B1["sample_bg_color\n四角采样背景色"]
        B2["chroma_key_remove\n距离→alpha"]
        B1 --> B2
    end
    subgraph step2["Step 2: SpillSuppressStep"]
        C["spill_suppress\n压低偏绿边缘的G通道"]
    end
    subgraph 输出["输出"]
        D["透明 PNG\n(bytes)"]
    end

    A --> B1
    B2 --> C --> D

    classDef io fill:#4A90D9,stroke:#2c6fad,color:#fff
    classDef algo fill:#52C41A,stroke:#389e0d,color:#fff
    classDef helper fill:#7B68EE,stroke:#5a4fcf,color:#fff

    class A,D io
    class B2,C algo
    class B1 helper
```

**执行顺序不能颠倒**：`spill_suppress` 依赖色键抠图产生的半透明边缘像素（`0 < alpha < 255`）作为定位依据。如果先做 spill suppress，此时 alpha 还全是 255，`edge_mask` 为空，等于白跑一遍什么也不做。

```python
steps=[
    AutoChromaKeyStep(transition_span=25),   # ① 先抠图
    SpillSuppressStep(green_ratio=1.05),      # ② 再修绿边
]
```

---

## 六、RembgStep 简介

`RembgStep` 走另一条路：用 AI 模型（ONNX 推理）直接识别前景，不依赖背景颜色。

```python
RembgStep(rembg_model="u2net")
# 可选模型：u2net | u2netp | isnet-general-use | birefnet-general
```

| 对比项 | ChromaKey 方案 | Rembg 方案 |
|---|---|---|
| 速度 | 快（纯 numpy 运算） | 慢（需加载 ONNX 模型） |
| 浅色/白色文字 | 处理良好 | 效果较差（易被忽略） |
| 复杂背景 | 依赖背景均匀 | 适应性强 |
| 适用场景 | AI 生成的纯色绿幕 | 自然图片、复杂背景 |

gpt-image-2 生成的绿幕背景足够均匀，优先使用 ChromaKey 方案。

---

## 七、配置速查

```python
cfg = Config(
    tasks=[
        Task(task_name="任务名（用作输出子目录名）", source="/path/to/images"),
    ],
    steps=[
        AutoChromaKeyStep(transition_span=25),   # 调这一个参数即可
        SpillSuppressStep(green_ratio=1.05),
    ],
    # 以下为可选参数，通常不需要改
    workers=4,          # 并发线程数
    save_steps=False,   # True 时每步保存一张，方便对比效果
    write_report=True,  # 生成 markdown 报告（含图片预览）
)
```

`source` 可以是：
- 单个图片文件路径：只处理这一张
- 目录路径：处理目录下所有 `.png / .jpg / .jpeg / .webp` 文件，并自动跳过文件名以 `_nobg` 结尾的文件（避免重复处理输出结果）

输出结构：

```
data/bg_remove/<YYYYMMDD_HHMMSS>/
├── summary_run.log
├── summary_report.md
└── <task_name>/
    ├── run.log
    ├── report.md
    └── <stem>_nobg_auto_chroma_key+spill_suppress.png
```
