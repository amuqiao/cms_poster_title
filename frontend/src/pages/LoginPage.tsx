import { useState } from 'react'
import { Form, Input, Button, Card, Typography, message, Space } from 'antd'
import { MailOutlined, LockOutlined } from '@ant-design/icons'
import { useNavigate, Link, Navigate } from 'react-router-dom'
import { authService } from '../services/auth'
import { useAuthStore } from '../store/authStore'

export function LoginPage() {
  const [loading, setLoading] = useState(false)
  const navigate = useNavigate()
  const { setTokens, setUser, isAuthenticated } = useAuthStore()

  if (isAuthenticated) return <Navigate to="/title-gen" replace />

  const handleSubmit = async (values: { email: string; password: string }) => {
    setLoading(true)
    try {
      const data = await authService.login(values.email, values.password)
      setTokens(data.access_token, data.refresh_token)
      const user = await authService.me()
      setUser(user)
      navigate('/title-gen')
    } catch (err: unknown) {
      const code = (err as { response?: { data?: { code?: string; message?: string } } })?.response?.data?.code
      const msg = (err as { response?: { data?: { message?: string } } })?.response?.data?.message
      if (code === 'AUTH_INVALID_CREDENTIALS') {
        message.error('邮箱或密码错误')
      } else {
        message.error(msg || '登录失败，请重试')
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: '#f0f2f5',
      }}
    >
      <Card style={{ width: 400, boxShadow: '0 4px 20px rgba(0,0,0,0.1)' }}>
        <Space direction="vertical" style={{ width: '100%', marginBottom: 24 }} align="center">
          <Typography.Title level={2} style={{ margin: 0 }}>
            AI 图像生成平台
          </Typography.Title>
          <Typography.Text type="secondary">登录您的账户</Typography.Text>
        </Space>

        <Form layout="vertical" onFinish={handleSubmit}>
          <Form.Item
            name="email"
            rules={[
              { required: true, message: '请输入邮箱' },
              { type: 'email', message: '邮箱格式不正确' },
            ]}
          >
            <Input prefix={<MailOutlined />} placeholder="邮箱" size="large" />
          </Form.Item>

          <Form.Item
            name="password"
            rules={[{ required: true, message: '请输入密码' }]}
          >
            <Input.Password prefix={<LockOutlined />} placeholder="密码" size="large" />
          </Form.Item>

          <Form.Item>
            <Button type="primary" htmlType="submit" size="large" block loading={loading}>
              登录
            </Button>
          </Form.Item>
        </Form>

        <Typography.Text type="secondary">
          没有账号？<Link to="/register">立即注册</Link>
        </Typography.Text>
      </Card>
    </div>
  )
}
