export interface User {
  id: string
  email: string
  is_active: boolean
  created_at: string
}

export interface Language {
  code: string
  display_name: string
  direction: 'ltr' | 'rtl'
  is_cjk: boolean
}

export interface Upload {
  id: string
  file_name: string
  file_type: string
  mime_type: string
  file_size: number
  created_at: string
}

export type TaskStatus = 'pending' | 'running' | 'done' | 'failed'
export type ResultType = 'transparent_png' | 'composite_jpg'

export interface TaskResult {
  id: string
  result_type: ResultType
  url: string
  order_index: number
}

export interface Task {
  task_id: string
  language: string
  status: TaskStatus
  results: TaskResult[]
  error_message?: string
}

export interface BatchSummary {
  batch_id: string
  created_at: string
  status: 'pending' | 'running' | 'done' | 'partial_failed' | 'failed'
  language_count: number
  done_count: number
}

export interface BatchDetail {
  batch_id: string
  created_at?: string
  tasks: Task[]
}

export interface TaskSummary {
  id: string
  batch_id: string
  type: string
  status: TaskStatus
  created_at: string
}

export interface PagedOut<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface SSEStatusChangeData {
  status: TaskStatus
  task_id: string
}

export interface SSEResultReadyData {
  id: string
  type: ResultType
  url: string
  order_index: number
}

export interface SSETaskDoneData {
  results: TaskResult[]
  position?: { x: number; y: number }
}

export interface SSETaskFailedData {
  error: string
  partial_results: TaskResult[]
}
