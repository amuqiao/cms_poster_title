import { useEffect, useRef, useCallback, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Empty, Layout } from 'antd'
import { CreateForm } from '../components/title-gen/CreateForm'
import { ResultsGrid } from '../components/title-gen/ResultsGrid'
import { useTitleGenStore } from '../store/titleGenStore'
import { useAuthStore } from '../store/authStore'
import { titleGenService } from '../services/titleGen'
import { languagesService } from '../services/languages'
import { createSSEConnection } from '../lib/sse'
import type { TaskResult } from '../types'

const { Sider, Content } = Layout

export function TitleGenPage() {
  const {
    batches,
    currentBatchId,
    currentBatchTasks,
    setBatches,
    setCurrentBatch,
    clearCurrentBatch,
    updateTaskStatus,
    addTaskResult,
    setTaskDone,
    setTaskFailed,
    initTasks,
  } = useTitleGenStore()

  const { accessToken } = useAuthStore()
  const [batchesLoading, setBatchesLoading] = useState(true)
  const [languageMap, setLanguageMap] = useState<Record<string, string>>({})
  const sseCleanups = useRef<Map<string, () => void>>(new Map())
  const [searchParams] = useSearchParams()

  const connectSSE = useCallback(
    (taskId: string) => {
      if (!accessToken || sseCleanups.current.has(taskId)) return
      const url = titleGenService.getStreamUrl(taskId)
      const cleanup = createSSEConnection(url, accessToken, {
        onStatusChange: (data) => updateTaskStatus(data.task_id, data.status),
        onResultReady: (data) => {
          addTaskResult(taskId, {
            id: data.id,
            result_type: data.type,
            url: data.url,
            order_index: data.order_index,
          } as TaskResult)
        },
        onTaskDone: (data) => {
          setTaskDone(taskId, data.results)
          sseCleanups.current.get(taskId)?.()
          sseCleanups.current.delete(taskId)
        },
        onTaskFailed: (data) => {
          setTaskFailed(taskId, data.error)
          sseCleanups.current.get(taskId)?.()
          sseCleanups.current.delete(taskId)
        },
      })
      sseCleanups.current.set(taskId, cleanup)
    },
    [accessToken, updateTaskStatus, addTaskResult, setTaskDone, setTaskFailed]
  )

  const loadBatches = useCallback(() => {
    setBatchesLoading(true)
    return titleGenService
      .listBatches()
      .then((data) => setBatches(data))
      .catch(() => {})
      .finally(() => setBatchesLoading(false))
  }, [setBatches])

  const handleSelectBatch = useCallback(
    async (batchId: string) => {
      if (batchId === currentBatchId) return
      sseCleanups.current.forEach((fn) => fn())
      sseCleanups.current.clear()
      try {
        const detail = await titleGenService.getBatch(batchId)
        setCurrentBatch(batchId, detail.tasks)
        detail.tasks.forEach((task) => {
          if (task.status === 'pending' || task.status === 'running') connectSSE(task.task_id)
        })
      } catch {
        clearCurrentBatch()
      }
    },
    [currentBatchId, setCurrentBatch, clearCurrentBatch, connectSSE]
  )

  useEffect(() => {
    languagesService.list()
      .then((langs) => {
        const map: Record<string, string> = {}
        langs.forEach((l) => { map[l.code] = l.display_name })
        setLanguageMap(map)
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    const batchIdFromUrl = searchParams.get('batch_id')
    // eslint-disable-next-line react-hooks/set-state-in-effect
    loadBatches().then(() => {
      if (batchIdFromUrl) handleSelectBatch(batchIdFromUrl)
    })
    return () => {
      sseCleanups.current.forEach((fn) => fn())
      sseCleanups.current.clear()
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const handleBatchCreated = useCallback(
    async (batchId: string) => {
      sseCleanups.current.forEach((fn) => fn())
      sseCleanups.current.clear()
      try {
        const detail = await titleGenService.getBatch(batchId)
        setCurrentBatch(batchId, detail.tasks)
        initTasks(detail.tasks)
        detail.tasks.forEach((task) => connectSSE(task.task_id))
      } catch { /* ignore */ }
      loadBatches()
    },
    [setCurrentBatch, initTasks, connectSSE, loadBatches]
  )

  const handleRetry = useCallback(
    async (taskId: string) => {
      try {
        await titleGenService.retryJob(taskId)
        updateTaskStatus(taskId, 'pending')
        sseCleanups.current.get(taskId)?.()
        sseCleanups.current.delete(taskId)
        connectSSE(taskId)
      } catch { /* ignore */ }
    },
    [updateTaskStatus, connectSSE]
  )

  const languageNames = useMemo(() => {
    const map: Record<string, string> = {}
    currentBatchTasks.forEach((t) => { map[t.language] = languageMap[t.language] ?? t.language })
    return map
  }, [currentBatchTasks, languageMap])

  return (
    <Layout style={{ height: '100vh' }}>
      <Sider
        width={320}
        style={{ background: '#fff', borderRight: '1px solid #f0f0f0', overflow: 'auto' }}
      >
        <div style={{ padding: 16 }}>
          <CreateForm
            batches={batches}
            currentBatchId={currentBatchId}
            batchesLoading={batchesLoading}
            onBatchCreated={handleBatchCreated}
            onSelectBatch={handleSelectBatch}
          />
        </div>
      </Sider>

      <Content style={{ overflow: 'auto', background: '#f5f5f5' }}>
        {currentBatchId ? (
          <div style={{ padding: 24 }}>
            <ResultsGrid
              tasks={currentBatchTasks}
              languageNames={languageNames}
              onRetry={handleRetry}
            />
          </div>
        ) : (
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%' }}>
            <Empty
              description="在左侧配置参数，点击「开始生成」"
              image={Empty.PRESENTED_IMAGE_SIMPLE}
            />
          </div>
        )}
      </Content>
    </Layout>
  )
}
