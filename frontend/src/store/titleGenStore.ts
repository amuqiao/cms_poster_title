import { create } from 'zustand'
import type { BatchSummary, Task, TaskResult, TaskStatus } from '../types'

interface TitleGenState {
  batches: BatchSummary[]
  currentBatchId: string | null
  currentBatchTasks: Task[]
  taskResultsMap: Record<string, Task>

  setBatches: (batches: BatchSummary[]) => void
  addBatch: (batch: BatchSummary) => void
  setCurrentBatch: (batchId: string, tasks: Task[]) => void
  clearCurrentBatch: () => void
  updateTaskStatus: (taskId: string, status: TaskStatus) => void
  addTaskResult: (taskId: string, result: TaskResult) => void
  setTaskDone: (taskId: string, results: TaskResult[]) => void
  setTaskFailed: (taskId: string, error: string) => void
  initTasks: (tasks: Task[]) => void
}

export const useTitleGenStore = create<TitleGenState>((set) => ({
  batches: [],
  currentBatchId: null,
  currentBatchTasks: [],
  taskResultsMap: {},

  setBatches: (batches) => set({ batches }),

  addBatch: (batch) =>
    set((state) => ({ batches: [batch, ...state.batches] })),

  setCurrentBatch: (batchId, tasks) => {
    const map: Record<string, Task> = {}
    tasks.forEach((t) => { map[t.task_id] = t })
    set({ currentBatchId: batchId, currentBatchTasks: tasks, taskResultsMap: map })
  },

  clearCurrentBatch: () =>
    set({ currentBatchId: null, currentBatchTasks: [], taskResultsMap: {} }),

  initTasks: (tasks) => {
    const map: Record<string, Task> = {}
    tasks.forEach((t) => { map[t.task_id] = { ...t, results: t.results ?? [] } })
    set({ taskResultsMap: map, currentBatchTasks: tasks })
  },

  updateTaskStatus: (taskId, status) =>
    set((state) => {
      const task = state.taskResultsMap[taskId]
      if (!task) return state
      const updated = { ...task, status }
      return {
        taskResultsMap: { ...state.taskResultsMap, [taskId]: updated },
        currentBatchTasks: state.currentBatchTasks.map((t) =>
          t.task_id === taskId ? updated : t
        ),
      }
    }),

  addTaskResult: (taskId, result) =>
    set((state) => {
      const task = state.taskResultsMap[taskId]
      if (!task) return state
      const results = [...(task.results ?? []), result]
      const updated = { ...task, results }
      return {
        taskResultsMap: { ...state.taskResultsMap, [taskId]: updated },
        currentBatchTasks: state.currentBatchTasks.map((t) =>
          t.task_id === taskId ? updated : t
        ),
      }
    }),

  setTaskDone: (taskId, results) =>
    set((state) => {
      const task = state.taskResultsMap[taskId]
      if (!task) return state
      const updated = { ...task, status: 'done' as TaskStatus, results }
      return {
        taskResultsMap: { ...state.taskResultsMap, [taskId]: updated },
        currentBatchTasks: state.currentBatchTasks.map((t) =>
          t.task_id === taskId ? updated : t
        ),
      }
    }),

  setTaskFailed: (taskId, error) =>
    set((state) => {
      const task = state.taskResultsMap[taskId]
      if (!task) return state
      const updated = { ...task, status: 'failed' as TaskStatus, error_message: error }
      return {
        taskResultsMap: { ...state.taskResultsMap, [taskId]: updated },
        currentBatchTasks: state.currentBatchTasks.map((t) =>
          t.task_id === taskId ? updated : t
        ),
      }
    }),
}))
