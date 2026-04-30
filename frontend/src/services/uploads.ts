import apiClient from '../lib/axios'
import type { Upload } from '../types'

export type FileType = 'reference_style' | 'poster_base'

export const uploadsService = {
  async upload(file: File, fileType: FileType): Promise<Upload> {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('file_type', fileType)
    const res = await apiClient.post('/v1/uploads', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return res.data
  },
}
