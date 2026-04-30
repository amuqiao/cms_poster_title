import apiClient from '../lib/axios'
import type { BatchDetail, BatchSummary, Task } from '../types'
import type { ImageGenModel } from '../types/textToImage'

export interface LanguageInput {
  language: string
  target_text: string
  extra_prompt?: string
  highlighted_words?: string
  batch_size?: number
  model?: string
}

export interface CreateBatchPayload {
  batch_id: string
  style_upload_id: string
  poster_upload_id?: string
  languages: LanguageInput[]
}

export interface CreateBatchResponse {
  tasks: Task[]
}

export const titleGenService = {
  async createBatch(payload: CreateBatchPayload): Promise<CreateBatchResponse> {
    const res = await apiClient.post('/v1/title-gen/batches', payload)
    return res.data
  },

  async listBatches(): Promise<BatchSummary[]> {
    const res = await apiClient.get('/v1/title-gen/batches')
    return res.data.batches
  },

  async getBatch(batchId: string): Promise<BatchDetail> {
    const res = await apiClient.get(`/v1/title-gen/batches/${batchId}`)
    return res.data
  },

  async retryJob(taskId: string): Promise<{ task_id: string; status: string }> {
    const res = await apiClient.post(`/v1/title-gen/jobs/${taskId}/retry`)
    return res.data
  },

  getStreamUrl(taskId: string): string {
    return `/api/v1/title-gen/jobs/${taskId}/stream`
  },

  getDownloadUrl(resultId: string): string {
    return `/api/v1/title-gen/results/${resultId}/download`
  },

  async listModels(): Promise<ImageGenModel[]> {
    const res = await apiClient.get<{ models: ImageGenModel[] }>('/v1/models')
    return res.data.models
  },
}
