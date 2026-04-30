import { List, Tag, Typography, Spin, Empty } from 'antd'
import { LoadingOutlined, CheckCircleOutlined, ExclamationCircleOutlined } from '@ant-design/icons'
import type { BatchSummary } from '../../types'

interface Props {
  batches: BatchSummary[]
  currentBatchId: string | null
  loading: boolean
  onSelect: (batchId: string) => void
}

function BatchStatus({ batch }: { batch: BatchSummary }) {
  const done = batch.done_count
  const total = batch.language_count
  if (batch.status === 'done') return <Tag color="success" icon={<CheckCircleOutlined />}>完成 {done}/{total}</Tag>
  if (batch.status === 'failed') return <Tag color="error" icon={<ExclamationCircleOutlined />}>失败</Tag>
  if (batch.status === 'partial_failed') return <Tag color="warning">部分失败 {done}/{total}</Tag>
  return <Tag color="processing" icon={<LoadingOutlined />}>进行中 {done}/{total}</Tag>
}

function formatTime(iso: string): string {
  const d = new Date(iso)
  return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

export function BatchSidebar({ batches, currentBatchId, loading, onSelect }: Props) {
  if (loading) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', padding: 24 }}>
        <Spin />
      </div>
    )
  }

  if (batches.length === 0) {
    return <Empty description="暂无历史记录" style={{ padding: 24 }} image={Empty.PRESENTED_IMAGE_SIMPLE} />
  }

  return (
    <List
      dataSource={batches}
      renderItem={(batch) => (
        <List.Item
          onClick={() => onSelect(batch.batch_id)}
          style={{
            cursor: 'pointer',
            padding: '12px 16px',
            background: batch.batch_id === currentBatchId ? '#e6f4ff' : undefined,
            borderLeft: batch.batch_id === currentBatchId ? '3px solid #1677ff' : '3px solid transparent',
          }}
        >
          <div style={{ width: '100%' }}>
            <div style={{ marginBottom: 4 }}>
              <BatchStatus batch={batch} />
            </div>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {formatTime(batch.created_at)}
            </Typography.Text>
          </div>
        </List.Item>
      )}
    />
  )
}
