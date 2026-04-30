import apiClient from '../lib/axios'
import type { Language } from '../types'

export const languagesService = {
  async list(): Promise<Language[]> {
    const res = await apiClient.get('/v1/languages')
    return res.data.languages
  },
}
