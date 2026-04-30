import { useEffect } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { ConfigProvider, App as AntApp, Spin } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { LoginPage } from './pages/LoginPage'
import { RegisterPage } from './pages/RegisterPage'
import { TitleGenPage } from './pages/TitleGenPage'
import { TasksPage } from './pages/TasksPage'
import { TextToImagePage } from './pages/TextToImagePage'
import { ProtectedRoute } from './components/common/ProtectedRoute'
import { AppLayout } from './components/common/AppLayout'
import { useAuthStore } from './store/authStore'
import { authService } from './services/auth'
import { setAuthStoreGetter } from './lib/axios'

function AppInit() {
  const { setTokens, setUser, clearAuth, isInitializing } = useAuthStore()

  useEffect(() => {
    setAuthStoreGetter(() => useAuthStore.getState())

    const init = async () => {
      const refreshToken = localStorage.getItem('refresh_token')
      if (!refreshToken) {
        clearAuth()
        return
      }
      try {
        const data = await authService.refresh(refreshToken)
        setTokens(data.access_token, refreshToken)
        const user = await authService.me()
        setUser(user)
      } catch {
        clearAuth()
      }
    }

    init()
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  if (isInitializing) return (
    <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh' }}>
      <Spin size="large" />
    </div>
  )

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route
          path="/title-gen"
          element={
            <ProtectedRoute>
              <AppLayout><TitleGenPage /></AppLayout>
            </ProtectedRoute>
          }
        />
        <Route
          path="/text-to-image"
          element={
            <ProtectedRoute>
              <AppLayout><TextToImagePage /></AppLayout>
            </ProtectedRoute>
          }
        />
        <Route
          path="/tasks"
          element={
            <ProtectedRoute>
              <AppLayout><TasksPage /></AppLayout>
            </ProtectedRoute>
          }
        />
        <Route path="/" element={<Navigate to="/title-gen" replace />} />
      </Routes>
    </BrowserRouter>
  )
}

export default function App() {
  return (
    <ConfigProvider locale={zhCN}>
      <AntApp>
        <AppInit />
      </AntApp>
    </ConfigProvider>
  )
}
