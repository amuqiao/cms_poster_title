import apiClient from '../lib/axios'
import type { CreateTaskPayload, ImageGenModel, ImageGenTask } from '../types/textToImage'

interface CreateTaskResponse {
  task_id: string
  status: string
}

interface TaskListResponse {
  total: number
  page: number
  page_size: number
  items: ImageGenTask[]
}

interface ModelsResponse {
  models: ImageGenModel[]
}

export const textToImageService = {
  createTask: (payload: CreateTaskPayload) =>
    apiClient.post<CreateTaskResponse>('/v1/image-gen/tasks', payload).then(r => r.data),

  listTasks: (params: { page: number; page_size: number }) =>
    apiClient.get<TaskListResponse>('/v1/image-gen/tasks', { params }).then(r => r.data),

  listModels: () =>
    apiClient.get<ModelsResponse>('/v1/models').then(r => r.data.models),

  getStreamUrl: (taskId: string) => `/api/v1/image-gen/tasks/${taskId}/stream`,

  getDownloadUrl: (resultId: string) => `/api/v1/image-gen/results/${resultId}/download`,
}
