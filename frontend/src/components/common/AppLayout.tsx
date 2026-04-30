import { useEffect, useState } from 'react'
import { Layout, Menu, Avatar, Dropdown, Space, Typography, Tooltip } from 'antd'
import type { MenuProps } from 'antd'
import {
  UserOutlined,
  LogoutOutlined,
  UnorderedListOutlined,
  VideoCameraOutlined,
  PictureOutlined,
  FileImageOutlined,
  FontColorsOutlined,
  MessageOutlined,
  SoundOutlined,
} from '@ant-design/icons'
import { useNavigate, useLocation } from 'react-router-dom'
import { useAuthStore } from '../../store/authStore'
import { authService } from '../../services/auth'

const { Sider, Content } = Layout

interface Props {
  children: React.ReactNode
}

const IMAGE_KEYS = ['/text-to-image', '/title-gen']

const navItems: MenuProps['items'] = [
  {
    key: 'chat',
    icon: <MessageOutlined />,
    label: <Tooltip title="规划中" placement="right"><span>对话</span></Tooltip>,
    disabled: true,
  },
  {
    key: 'image-group',
    icon: <PictureOutlined />,
    label: '图像',
    children: [
      { key: '/text-to-image', icon: <FileImageOutlined />, label: '文生图' },
      { key: '/title-gen', icon: <FontColorsOutlined />, label: '标题生图' },
    ],
  },
  {
    key: 'video',
    icon: <VideoCameraOutlined />,
    label: <Tooltip title="规划中" placement="right"><span>视频</span></Tooltip>,
    disabled: true,
  },
  {
    key: 'audio',
    icon: <SoundOutlined />,
    label: <Tooltip title="规划中" placement="right"><span>音频</span></Tooltip>,
    disabled: true,
  },
  { type: 'divider' },
  { key: '/tasks', icon: <UnorderedListOutlined />, label: '任务中心' },
]

export function AppLayout({ children }: Props) {
  const navigate = useNavigate()
  const location = useLocation()
  const { user, clearAuth } = useAuthStore()
  const [collapsed, setCollapsed] = useState(false)
  const [openKeys, setOpenKeys] = useState<string[]>(() =>
    IMAGE_KEYS.includes(location.pathname) ? ['image-group'] : []
  )

  // Auto-expand image group when navigating to an image sub-route
  useEffect(() => {
    if (IMAGE_KEYS.includes(location.pathname)) {
      setOpenKeys((prev) => prev.includes('image-group') ? prev : [...prev, 'image-group'])
    }
  }, [location.pathname])

  const handleLogout = async () => {
    const refreshToken = localStorage.getItem('refresh_token')
    if (refreshToken) {
      try { await authService.logout(refreshToken) } catch { /* ignore */ }
    }
    clearAuth()
    navigate('/login')
  }

  const userMenu = {
    items: [
      { key: 'logout', icon: <LogoutOutlined />, label: '退出登录', onClick: handleLogout },
    ],
  }

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        theme="dark"
        width={220}
      >
        <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
          <div style={{
            height: 56,
            display: 'flex',
            alignItems: 'center',
            padding: '0 20px',
            borderBottom: '1px solid rgba(255,255,255,0.08)',
            flexShrink: 0,
            overflow: 'hidden',
          }}>
            <Typography.Text style={{ color: '#fff', fontSize: 15, fontWeight: 600, whiteSpace: 'nowrap' }}>
              {collapsed ? 'AI' : 'AI 图像平台'}
            </Typography.Text>
          </div>

          <Menu
            theme="dark"
            mode="inline"
            inlineCollapsed={collapsed}
            selectedKeys={[location.pathname]}
            openKeys={collapsed ? [] : openKeys}
            onOpenChange={(keys) => setOpenKeys(keys)}
            items={navItems}
            onClick={({ key }) => { if (key.startsWith('/')) navigate(key) }}
            style={{ flex: 1, borderRight: 0, overflowY: 'auto' }}
          />

          <div style={{
            padding: collapsed ? '12px 0' : '12px 16px',
            borderTop: '1px solid rgba(255,255,255,0.08)',
            flexShrink: 0,
            display: 'flex',
            justifyContent: collapsed ? 'center' : 'flex-start',
          }}>
            <Dropdown menu={userMenu} placement="topRight">
              <Space style={{ cursor: 'pointer' }}>
                <Avatar icon={<UserOutlined />} size="small" />
                {!collapsed && (
                  <Typography.Text
                    ellipsis
                    style={{ color: 'rgba(255,255,255,0.85)', maxWidth: 130 }}
                  >
                    {user?.email ?? ''}
                  </Typography.Text>
                )}
              </Space>
            </Dropdown>
          </div>
        </div>
      </Sider>

      <Layout>
        <Content style={{ height: '100vh', overflow: 'auto' }}>
          {children}
        </Content>
      </Layout>
    </Layout>
  )
}
