import { create } from 'zustand'
import type { ImageGenResult, ImageGenTask } from '../types/textToImage'

interface TextToImageState {
  tasks: ImageGenTask[]
  totalTasks: number
  activeTaskId: string | null

  setHistory: (tasks: ImageGenTask[], total: number) => void
  prependTask: (task: ImageGenTask) => void
  updateTask: (taskId: string, patch: Partial<ImageGenTask>) => void
  appendResult: (taskId: string, result: ImageGenResult) => void
  setActive: (taskId: string | null) => void
}

export const useTextToImageStore = create<TextToImageState>((set) => ({
  tasks: [],
  totalTasks: 0,
  activeTaskId: null,

  setHistory: (tasks, total) => set({ tasks, totalTasks: total }),

  prependTask: (task) =>
    set((s) => ({ tasks: [task, ...s.tasks], totalTasks: s.totalTasks + 1 })),

  updateTask: (taskId, patch) =>
    set((s) => ({
      tasks: s.tasks.map((t) => (t.task_id === taskId ? { ...t, ...patch } : t)),
    })),

  appendResult: (taskId, result) =>
    set((s) => ({
      tasks: s.tasks.map((t) =>
        t.task_id === taskId ? { ...t, results: [...t.results, result] } : t
      ),
    })),

  setActive: (taskId) => set({ activeTaskId: taskId }),
}))
