import apiClient from '../lib/axios'
import type { User } from '../types'

export interface LoginResponse {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
}

export const authService = {
  async register(email: string, password: string): Promise<User> {
    const res = await apiClient.post('/v1/auth/register', { email, password })
    return res.data
  },

  async login(email: string, password: string): Promise<LoginResponse> {
    const res = await apiClient.post('/v1/auth/login', { email, password })
    return res.data
  },

  async refresh(refreshToken: string): Promise<{ access_token: string }> {
    const res = await apiClient.post('/v1/auth/refresh', { refresh_token: refreshToken })
    return res.data
  },

  async logout(refreshToken: string): Promise<void> {
    await apiClient.post('/v1/auth/logout', { refresh_token: refreshToken })
  },

  async me(): Promise<User> {
    const res = await apiClient.get('/v1/auth/me')
    return res.data
  },
}
