# 前端 API 路径双重前缀踩坑

> **文档职责**：记录 axios `baseURL` 与 service 层路径拼接导致请求 404、页面功能整体失效的完整排查与修复过程；重点说明症状与根因之间的间接链路。
> **适用场景**：前端新增 service 文件后发现页面数据不加载、组件不渲染；或排查 axios 请求路径类问题时参考。
> **目标读者**：熟悉 FastAPI + React 开发，但对 axios `baseURL` 拼接规则不熟悉的工程师。
> **维护规范**：`lib/axios.ts` 中 `baseURL` 变更时同步更新本文档§二的规则说明；新增 service 文件时按§四的检查清单验证路径。

---

## 一、故障现象

文生图页面打开后：

- 左侧表单只显示提示词输入框和生成按钮
- **模型厂商选择、模型下拉、动态参数面板全部不渲染**
- 参考图上传区显示为禁用状态，无法点击和拖拽
- 历史记录列表为空

代码逻辑看起来完全正确，组件的条件渲染、状态管理、props 传递均无明显问题。

---

## 二、根因：axios baseURL 与路径拼接规则

项目的 HTTP 客户端在 `lib/axios.ts` 中配置：

```typescript
const apiClient = axios.create({
  baseURL: '/api',
  timeout: 30000,
})
```

axios 的路径拼接规则是：**`baseURL` + 调用时传入的路径**。

| 传入路径 | 实际请求 |
|---------|---------|
| `/v1/models` | `/api/v1/models` ✅ |
| `/api/v1/models` | `/api/api/v1/models` ❌ 404 |

新建的 `services/textToImage.ts` 中，所有路径误写了 `/api` 前缀：

```typescript
// ❌ 错误写法
listModels: () =>
  apiClient.get('/api/v1/models').then(r => r.data.models),

listTasks: (params) =>
  apiClient.get('/api/v1/image-gen/tasks', { params }).then(r => r.data),

createTask: (payload) =>
  apiClient.post('/api/v1/image-gen/tasks', payload).then(r => r.data),
```

所有请求实际打到了 `/api/api/v1/...`，后端返回 404。

---

## 三、症状链：一个路径错误怎么让整个页面失效

这个 bug 的隐蔽性在于：**404 被静默吞掉，没有任何可见报错**，但通过状态联动，一个错误拖垮了整个页面。

```
listModels() 请求 404
  → .catch(() => {}) 静默忽略
  → models 状态永远为 []

models = [] → selectedModel = null
  → ModelSelector 条件不满足，不渲染       ← 模型选择消失
  → ParamsPanel 条件不满足，不渲染          ← 参数面板消失
  → supportsEdit = selectedModel?.supports_edit ?? false = false
  → Upload.Dragger disabled={true}         ← 参考图上传禁用

listTasks() 请求 404
  → tasks 状态永远为 []                    ← 历史记录为空
```

三个独立的页面功能全部失效，表面看像是组件渲染 bug，实际是网络请求 404。

---

## 四、诊断方法

靠读代码排查不出来，需要看**实际发出的 HTTP 请求**。

最直接的方式是查后端日志，不需要打开浏览器 DevTools：

```bash
tail -50 backend/logs/uvicorn.log
```

关键一行暴露了一切：

```
GET /api/api/v1/models HTTP/1.1" 404 Not Found
GET /api/api/v1/image-gen/tasks?page=1&page_size=20 HTTP/1.1" 404 Not Found
```

路径里出现 `/api/api/`，双重前缀，立刻定位到 service 文件的路径写法。

> 浏览器 DevTools → Network 标签同样可以看到，但需要手动打开；后端日志在服务端直接可查，排查速度更快。

---

## 五、修复

`services/textToImage.ts` 中所有路径去掉 `/api` 前缀：

```typescript
// ✅ 正确写法
listModels: () =>
  apiClient.get('/v1/models').then(r => r.data.models),

listTasks: (params) =>
  apiClient.get('/v1/image-gen/tasks', { params }).then(r => r.data),

createTask: (payload) =>
  apiClient.post('/v1/image-gen/tasks', payload).then(r => r.data),
```

SSE 和下载 URL 不走 apiClient，直接拼完整路径，规则不同，不受影响：

```typescript
getStreamUrl: (taskId) => `/api/v1/image-gen/tasks/${taskId}/stream`,
getDownloadUrl: (resultId) => `/api/v1/image-gen/results/${resultId}/download`,
```

---

## 六、同次排查中发现的其他问题

诊断过程中还发现了三个不相关但同样影响页面的问题，一并记录。

### 6.1 Ant Design Sider 不能直接加 `display: flex`

`display: flex` 写在 `<Sider>` 的 `style` 上会作用于 `<aside>` 元素本身，破坏 Ant Design 内部 `.ant-layout-sider-children` 的高度继承，导致内容区域布局错乱，内容看起来不可见。

```tsx
// ❌ 错误：display flex 直接加在 Sider 上
<Sider style={{ display: 'flex', flexDirection: 'column' }}>

// ✅ 正确：Sider 只设背景/边框，flex 布局用内部 wrapper div 实现
<Sider style={{ background: '#fff', borderRight: '1px solid #f0f0f0', overflow: 'auto' }}>
  <div style={{ padding: 16 }}>
```

### 6.2 Tooltip 包裹 disabled 元素不响应鼠标事件

Ant Design 的 disabled 组件会设置 `pointer-events: none`，导致 `Tooltip` 收不到 hover 事件，提示永远不弹出。

```tsx
// ❌ 错误：Tooltip 直接包裹 disabled 组件
<Tooltip title="不支持">
  <Upload.Dragger disabled />
</Tooltip>

// ✅ 正确：用 <span> 作为事件代理层
<Tooltip title={!supportsEdit ? '当前模型不支持参考图' : undefined}>
  <span style={{ display: 'block' }}>
    <Upload.Dragger disabled={!supportsEdit} />
  </span>
</Tooltip>
```

### 6.3 service 层防御性编码

后端字段尚未加载时，`selectedModel.params` 为 `undefined`，直接访问 `.length` 会抛 TypeError。

```tsx
// ❌ 可能崩溃
{selectedModel && selectedModel.params.length > 0 && <ParamsPanel />}

// ✅ 加 ?? [] 兜底
{selectedModel && (selectedModel.params ?? []).length > 0 && <ParamsPanel />}
```

---

## 七、新增 service 文件的路径检查清单

每次新建 `services/*.ts` 文件，在提交前检查以下两点：

1. **`apiClient` 调用的路径以 `/v1/` 开头，不加 `/api` 前缀**
2. **SSE / 下载等不走 apiClient 的 URL 拼完整路径（包含 `/api/v1/`）**

对照项目中已有的正确示例：

```typescript
// services/titleGen.ts — 正确参考
listBatches: () =>
  apiClient.get('/v1/title-gen/batches').then(r => r.data),      // ✅ /v1/ 开头

getStreamUrl: (taskId) =>
  `/api/v1/title-gen/jobs/${taskId}/stream`,                      // ✅ 完整路径
```
