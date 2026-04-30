import axios from 'axios'

const apiClient = axios.create({
  baseURL: '/api',
  timeout: 30000,
})

// Lazy import to avoid circular dependency
let getAuthStore: () => { accessToken: string | null; setTokens: (a: string, r: string) => void; clearAuth: () => void }

export function setAuthStoreGetter(getter: typeof getAuthStore) {
  getAuthStore = getter
}

let isRefreshing = false
let refreshQueue: Array<(token: string) => void> = []

apiClient.interceptors.request.use((config) => {
  if (getAuthStore) {
    const { accessToken } = getAuthStore()
    if (accessToken) {
      config.headers.Authorization = `Bearer ${accessToken}`
    }
  }
  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config
    if (error.response?.status === 401 && !originalRequest._retry) {
      originalRequest._retry = true

      const refreshToken = localStorage.getItem('refresh_token')
      if (!refreshToken) {
        getAuthStore?.().clearAuth()
        window.location.href = '/login'
        return Promise.reject(error)
      }

      if (isRefreshing) {
        return new Promise((resolve) => {
          refreshQueue.push((token) => {
            originalRequest.headers.Authorization = `Bearer ${token}`
            resolve(apiClient(originalRequest))
          })
        })
      }

      isRefreshing = true
      try {
        const response = await axios.post('/api/v1/auth/refresh', { refresh_token: refreshToken })
        const { access_token } = response.data
        getAuthStore?.().setTokens(access_token, refreshToken)
        refreshQueue.forEach((cb) => cb(access_token))
        refreshQueue = []
        originalRequest.headers.Authorization = `Bearer ${access_token}`
        return apiClient(originalRequest)
      } catch {
        getAuthStore?.().clearAuth()
        window.location.href = '/login'
        return Promise.reject(error)
      } finally {
        isRefreshing = false
      }
    }
    return Promise.reject(error)
  }
)

export default apiClient
