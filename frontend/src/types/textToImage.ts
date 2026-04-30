export interface ModelParam {
  name: string
  label: string
  type: 'integer' | 'select'
  min?: number
  max?: number
  options?: string[]
  default: number | string
}

export interface ImageGenModel {
  id: string
  vendor: string
  display_name: string
  supports_edit: boolean
  params: ModelParam[]
}

export interface ImageGenResult {
  id: string
  order_index: number
  url: string
}

export interface ImageGenTask {
  task_id: string
  prompt: string
  model_id: string
  status: 'pending' | 'running' | 'done' | 'failed'
  mode: 'generate' | 'edit'
  created_at: string
  results: ImageGenResult[]
  error?: string
}

export interface CreateTaskPayload {
  model_id: string
  prompt: string
  ref_image_upload_id?: string
  params: Record<string, number | string>
}

export type SSEStatusChange = { event: 'status_change'; task_id: string; status: string }
export type SSEResultReady  = { event: 'result_ready';  task_id: string; order_index: number; result: ImageGenResult }
export type SSETaskDone     = { event: 'task_done';     task_id: string; results: ImageGenResult[] }
export type SSETaskFailed   = { event: 'task_failed';   task_id: string; error: string }
export type SSEEvent = SSEStatusChange | SSEResultReady | SSETaskDone | SSETaskFailed
