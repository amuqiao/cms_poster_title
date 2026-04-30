import { Alert, Button, Card, Skeleton, Tag, Typography } from 'antd'
import { DownloadOutlined, ReloadOutlined } from '@ant-design/icons'
import { AuthImage } from './AuthImage'
import { useAuthStore } from '../../store/authStore'

export interface JobResultItem {
  orderIndex: number
  primaryUrl: string
  primaryLabel?: string
  primaryFilename: string
  secondaryUrl?: string
  secondaryLabel?: string
  secondaryFilename?: string
}

interface Props {
  label?: string
  status: 'pending' | 'running' | 'done' | 'failed'
  results: JobResultItem[]
  expectedCount?: number
  errorMessage?: string
  onRetry?: () => void
  variant?: 'card' | 'standalone'
}

async function downloadWithAuth(url: string, token: string, filename: string) {
  const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
  const blob = await res.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}

export function JobResultCard({
  label,
  status,
  results,
  expectedCount = 1,
  errorMessage,
  onRetry,
  variant = 'card',
}: Props) {
  const { accessToken } = useAuthStore()

  const isLoading = status === 'pending' || status === 'running'
  const skeletonCount = isLoading ? Math.max(expectedCount - results.length, 0) : 0
  const total = results.length + skeletonCount
  const itemWidth = total <= 1 ? '100%' : 'calc(50% - 6px)'

  const handleDownload = (url: string, filename: string) => {
    if (!accessToken) return
    downloadWithAuth(url, accessToken, filename)
  }

  const sorted = [...results].sort((a, b) => a.orderIndex - b.orderIndex)
  const showOrderLabel = total > 1

  const imageGrid = (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
      {sorted.map((item) => (
        <div key={item.orderIndex} style={{ width: itemWidth, minWidth: 0 }}>
          {showOrderLabel && (
            <Typography.Text type="secondary" style={{ fontSize: 11, display: 'block', marginBottom: 4 }}>
              第 {item.orderIndex + 1} 张
            </Typography.Text>
          )}
          <div style={{ marginBottom: 6 }}>
            <AuthImage
              url={item.primaryUrl}
              alt={label ? `${label} ${item.orderIndex + 1}` : `图片 ${item.orderIndex + 1}`}
              style={{ width: '100%', borderRadius: 6, display: 'block' }}
            />
          </div>
          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
            <Button
              size="small"
              icon={<DownloadOutlined />}
              onClick={() => handleDownload(item.primaryUrl, item.primaryFilename)}
            >
              {item.primaryLabel ?? '下载'}
            </Button>
            {item.secondaryUrl && item.secondaryFilename && (
              <Button
                size="small"
                icon={<DownloadOutlined />}
                onClick={() => handleDownload(item.secondaryUrl!, item.secondaryFilename!)}
              >
                {item.secondaryLabel ?? '下载备用'}
              </Button>
            )}
          </div>
        </div>
      ))}

      {Array.from({ length: skeletonCount }).map((_, i) => (
        <div key={`sk-${i}`} style={{ width: itemWidth, minWidth: 0 }}>
          <Skeleton.Image active style={{ width: '100%', height: 220, borderRadius: 6 }} />
        </div>
      ))}
    </div>
  )

  if (variant === 'standalone') {
    return (
      <div style={{ padding: 24 }}>
        <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 16 }}>
          {status === 'done' && `已完成 · ${results.length} 张`}
          {status === 'running' && '生成中...'}
          {status === 'pending' && '排队中...'}
          {status === 'failed' && `失败：${errorMessage ?? '未知错误'}`}
        </Typography.Text>
        {status === 'failed' ? (
          <Alert
            type="error"
            message={errorMessage ?? '生成失败，请重试'}
            action={
              onRetry && (
                <Button size="small" icon={<ReloadOutlined />} onClick={onRetry}>
                  重试
                </Button>
              )
            }
          />
        ) : (
          imageGrid
        )}
      </div>
    )
  }

  const cardTitle = (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
      {label && <span style={{ fontSize: 13 }}>{label}</span>}
      {status === 'pending' && <Tag color="default">排队中</Tag>}
      {status === 'running' && <Tag color="processing">生成中</Tag>}
      {status === 'done' && <Tag color="success">完成</Tag>}
      {status === 'failed' && <Tag color="error">失败</Tag>}
      {status === 'done' && results.length > 1 && (
        <Typography.Text type="secondary" style={{ fontSize: 11 }}>
          {results.length} 张
        </Typography.Text>
      )}
    </div>
  )

  const cardExtra = onRetry && (
    <Button size="small" type="text" icon={<ReloadOutlined />} onClick={onRetry}>
      重新生成
    </Button>
  )

  return (
    <Card size="small" title={cardTitle} extra={cardExtra}>
      {status === 'failed' ? (
        <Alert
          type="error"
          message={errorMessage ?? '生成失败，请重试'}
          action={
            onRetry && (
              <Button size="small" icon={<ReloadOutlined />} onClick={onRetry}>
                重试
              </Button>
            )
          }
        />
      ) : isLoading && results.length === 0 ? (
        <Skeleton active paragraph={{ rows: 3 }} />
      ) : (
        imageGrid
      )}
    </Card>
  )
}
