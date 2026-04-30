import { useState } from 'react'
import { Form, Input, Button, Card, Typography, message, Space } from 'antd'
import { MailOutlined, LockOutlined } from '@ant-design/icons'
import { useNavigate, Link, Navigate } from 'react-router-dom'
import { authService } from '../services/auth'
import { useAuthStore } from '../store/authStore'

export function RegisterPage() {
  const [loading, setLoading] = useState(false)
  const navigate = useNavigate()
  const { setTokens, setUser, isAuthenticated } = useAuthStore()

  if (isAuthenticated) return <Navigate to="/title-gen" replace />

  const handleSubmit = async (values: { email: string; password: string; confirmPassword: string }) => {
    setLoading(true)
    try {
      await authService.register(values.email, values.password)
      const data = await authService.login(values.email, values.password)
      setTokens(data.access_token, data.refresh_token)
      const user = await authService.me()
      setUser(user)
      message.success('注册成功，已自动登录')
      navigate('/title-gen')
    } catch (err: unknown) {
      const code = (err as { response?: { data?: { code?: string; message?: string } } })?.response?.data?.code
      if (code === 'AUTH_EMAIL_EXISTS') {
        message.error('邮箱已注册')
      } else if (code === 'AUTH_WEAK_PASSWORD') {
        message.error('密码需至少 8 位，含字母和数字')
      } else {
        message.error('注册失败，请重试')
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
            创建账户
          </Typography.Title>
          <Typography.Text type="secondary">加入 AI 图像生成平台</Typography.Text>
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
            rules={[
              { required: true, message: '请输入密码' },
              { min: 8, message: '密码至少 8 位' },
              {
                validator: (_, value) =>
                  value && /[a-zA-Z]/.test(value) && /\d/.test(value)
                    ? Promise.resolve()
                    : Promise.reject(new Error('密码需包含字母和数字')),
              },
            ]}
          >
            <Input.Password prefix={<LockOutlined />} placeholder="密码（至少 8 位，含字母和数字）" size="large" />
          </Form.Item>

          <Form.Item
            name="confirmPassword"
            dependencies={['password']}
            rules={[
              { required: true, message: '请确认密码' },
              ({ getFieldValue }) => ({
                validator(_, value) {
                  if (!value || getFieldValue('password') === value) {
                    return Promise.resolve()
                  }
                  return Promise.reject(new Error('两次输入密码不一致'))
                },
              }),
            ]}
          >
            <Input.Password prefix={<LockOutlined />} placeholder="确认密码" size="large" />
          </Form.Item>

          <Form.Item>
            <Button type="primary" htmlType="submit" size="large" block loading={loading}>
              注册
            </Button>
          </Form.Item>
        </Form>

        <Typography.Text type="secondary">
          已有账号？<Link to="/login">立即登录</Link>
        </Typography.Text>
      </Card>
    </div>
  )
}
