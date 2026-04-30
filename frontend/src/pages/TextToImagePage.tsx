import { useCallback, useEffect, useRef, useState } from 'react'
import { Layout, Typography, message } from 'antd'
import { DownOutlined } from '@ant-design/icons'
import { GenerateForm } from '../components/text-to-image/GenerateForm'
import { ResultGallery } from '../components/text-to-image/ResultGallery'
import { HistoryList } from '../components/text-to-image/HistoryList'
import { useTextToImageStore } from '../store/textToImageStore'
import { useAuthStore } from '../store/authStore'
import { textToImageService } from '../services/textToImage'
import { uploadsService } from '../services/uploads'
import { createSSEConnection } from '../lib/sse'
import type { ImageGenModel, ImageGenResult, ImageGenTask } from '../types/textToImage'

const { Sider, Content } = Layout

function buildDefaultParams(model: ImageGenModel): Record<string, number | string> {
  const out: Record<string, number | string> = {}
  for (const p of model.params) out[p.name] = p.default
  return out
}

export function TextToImagePage() {
  const { tasks, activeTaskId, setHistory, prependTask, updateTask, appendResult, setActive } =
    useTextToImageStore()
  const { accessToken } = useAuthStore()

  const [models, setModels] = useState<ImageGenModel[]>([])
  const [selectedModel, setSelectedModel] = useState<ImageGenModel | null>(null)
  const [prompt, setPrompt] = useState('')
  const [params, setParams] = useState<Record<string, number | string>>({})
  const [refUploadId, setRefUploadId] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)

  const sseCleanups = useRef<Map<string, () => void>>(new Map())

  const connectSSE = useCallback(
    (taskId: string) => {
      if (!accessToken || sseCleanups.current.has(taskId)) return
      const cleanup = createSSEConnection(
        textToImageService.getStreamUrl(taskId),
        accessToken,
        {
          onStatusChange: (data) => updateTask(taskId, { status: data.status as ImageGenTask['status'] }),
          onResultReady: (data) => {
            const d = data as unknown as { result: { id: string; url: string }; order_index: number }
            appendResult(taskId, { id: d.result.id, url: d.result.url, order_index: d.order_index })
          },
          onTaskDone: (data) => {
            const d = data as unknown as { results: ImageGenResult[] }
            updateTask(taskId, { status: 'done', results: d.results })
            sseCleanups.current.get(taskId)?.()
            sseCleanups.current.delete(taskId)
          },
          onTaskFailed: (data) => {
            updateTask(taskId, { status: 'failed', error: (data as unknown as { error: string }).error })
            sseCleanups.current.get(taskId)?.()
            sseCleanups.current.delete(taskId)
          },
        }
      )
      sseCleanups.current.set(taskId, cleanup)
    },
    [accessToken, updateTask, appendResult]
  )

  useEffect(() => {
    textToImageService.listModels()
      .then((list) => {
        setModels(list)
        if (list.length > 0) {
          setSelectedModel(list[0])
          setParams(buildDefaultParams(list[0]))
        }
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    textToImageService.listTasks({ page: 1, page_size: 20 })
      .then((data) => {
        setHistory(data.items, data.total)
        data.items.forEach((t) => {
          if (t.status === 'pending' || t.status === 'running') connectSSE(t.task_id)
        })
        if (data.items.length > 0) setHistoryOpen(true)
      })
      .catch(() => {})
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    return () => {
      sseCleanups.current.forEach((fn) => fn())
      sseCleanups.current.clear()
    }
  }, [])

  const handleModelChange = (modelId: string, model: ImageGenModel) => {
    setSelectedModel(model)
    setParams(buildDefaultParams(model))
    setRefUploadId(null)
  }

  const handleParamChange = (name: string, value: number | string) =>
    setParams((prev) => ({ ...prev, [name]: value }))

  const handleRefImageUpload = async (file: File) => {
    try {
      const upload = await uploadsService.upload(file, 'reference_style')
      setRefUploadId(upload.id)
    } catch {
      message.error('上传参考图失败')
    }
  }

  const handleRefImageRemove = () => setRefUploadId(null)

  const handleSubmit = async () => {
    if (!selectedModel || !prompt.trim()) return
    setSubmitting(true)
    try {
      const payload = {
        model_id: selectedModel.id,
        prompt: prompt.trim(),
        params,
        ...(refUploadId ? { ref_image_upload_id: refUploadId } : {}),
      }
      const { task_id } = await textToImageService.createTask(payload)
      const newTask: ImageGenTask = {
        task_id,
        prompt: payload.prompt,
        model_id: selectedModel.id,
        status: 'pending',
        mode: refUploadId ? 'edit' : 'generate',
        created_at: new Date().toISOString(),
        results: [],
      }
      prependTask(newTask)
      setActive(task_id)
      connectSSE(task_id)
      setHistoryOpen(true)
    } catch {
      message.error('提交失败，请重试')
    } finally {
      setSubmitting(false)
    }
  }

  const activeTask = tasks.find((t) => t.task_id === activeTaskId) ?? null
  const expectedCount = activeTask ? (Number(params.n) || 1) : 0

  return (
    <Layout style={{ height: '100vh' }}>
      <Sider
        width={320}
        style={{ background: '#fff', borderRight: '1px solid #f0f0f0', overflow: 'auto' }}
      >
        <div style={{ padding: 16 }}>
          <GenerateForm
            models={models}
            selectedModel={selectedModel}
            prompt={prompt}
            params={params}
            refUploadId={refUploadId}
            submitting={submitting}
            onPromptChange={setPrompt}
            onModelChange={handleModelChange}
            onParamChange={handleParamChange}
            onRefImageUpload={handleRefImageUpload}
            onRefImageRemove={handleRefImageRemove}
            onSubmit={handleSubmit}
          />

          {/* 历史记录（折叠） */}
          <div style={{ margin: '0 -16px', borderTop: '1px solid #f0f0f0', marginTop: 16 }}>
            <div
              onClick={() => setHistoryOpen(!historyOpen)}
              style={{
                display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                padding: '10px 16px', cursor: 'pointer',
              }}
            >
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                历史记录{tasks.length > 0 ? `（${tasks.length}）` : ''}
              </Typography.Text>
              <DownOutlined
                style={{
                  fontSize: 10, color: '#8c8c8c', transition: 'transform 0.2s',
                  transform: historyOpen ? 'rotate(180deg)' : 'none',
                }}
              />
            </div>
            {historyOpen && (
              <div style={{ padding: '0 8px 8px' }}>
                <HistoryList
                  tasks={tasks}
                  activeTaskId={activeTaskId}
                  onSelect={(id) => setActive(id)}
                />
              </div>
            )}
          </div>
        </div>
      </Sider>

      <Content style={{ overflow: 'auto', background: '#f5f5f5' }}>
        <ResultGallery task={activeTask} expectedCount={expectedCount} />
      </Content>
    </Layout>
  )
}
