import { create } from 'zustand'
import type { User } from '../types'

interface AuthState {
  accessToken: string | null
  user: User | null
  isAuthenticated: boolean
  isInitializing: boolean
  setTokens: (accessToken: string, refreshToken: string) => void
  setUser: (user: User) => void
  clearAuth: () => void
  setInitializing: (v: boolean) => void
}

export const useAuthStore = create<AuthState>((set) => ({
  accessToken: null,
  user: null,
  isAuthenticated: false,
  isInitializing: true,

  setTokens: (accessToken, refreshToken) => {
    localStorage.setItem('refresh_token', refreshToken)
    set({ accessToken, isAuthenticated: true, isInitializing: false })
  },

  setUser: (user) => set({ user }),

  clearAuth: () => {
    localStorage.removeItem('refresh_token')
    set({ accessToken: null, user: null, isAuthenticated: false, isInitializing: false })
  },

  setInitializing: (v) => set({ isInitializing: v }),
}))
