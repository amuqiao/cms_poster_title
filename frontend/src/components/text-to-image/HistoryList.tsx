import { Button, List, Space, Tag, Typography, message } from 'antd'
import { CopyOutlined } from '@ant-design/icons'
import type { ImageGenTask } from '../../types/textToImage'

const statusColor: Record<string, string> = {
  pending: 'default',
  running: 'processing',
  done: 'success',
  failed: 'error',
}

const statusLabel: Record<string, string> = {
  pending: '排队中',
  running: '生成中',
  done: '完成',
  failed: '失败',
}

interface Props {
  tasks: ImageGenTask[]
  activeTaskId: string | null
  onSelect: (taskId: string) => void
}

export function HistoryList({ tasks, activeTaskId, onSelect }: Props) {
  const copyPrompt = (prompt: string, e: React.MouseEvent) => {
    e.stopPropagation()
    navigator.clipboard.writeText(prompt).then(() => message.success('已复制'))
  }

  if (tasks.length === 0) {
    return (
      <Typography.Text type="secondary" style={{ fontSize: 12, padding: '8px 0', display: 'block' }}>
        暂无历史记录
      </Typography.Text>
    )
  }

  return (
    <List
      size="small"
      dataSource={tasks}
      renderItem={(task) => (
        <List.Item
          onClick={() => onSelect(task.task_id)}
          style={{
            cursor: 'pointer',
            borderRadius: 6,
            padding: '6px 8px',
            background: task.task_id === activeTaskId ? '#e6f4ff' : 'transparent',
          }}
        >
          <Space direction="vertical" size={2} style={{ width: '100%' }}>
            <Space style={{ width: '100%', justifyContent: 'space-between' }}>
              <Tag color={statusColor[task.status]}>{statusLabel[task.status]}</Tag>
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                {new Date(task.created_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}
              </Typography.Text>
            </Space>
            <Typography.Text
              ellipsis
              style={{ fontSize: 12, maxWidth: '100%', display: 'block' }}
              title={task.prompt}
            >
              {task.prompt}
            </Typography.Text>
            <Space style={{ justifyContent: 'space-between', width: '100%' }}>
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>{task.model_id}</Typography.Text>
              <Button
                size="small"
                type="text"
                icon={<CopyOutlined />}
                onClick={(e) => copyPrompt(task.prompt, e)}
                style={{ fontSize: 11, height: 20, padding: '0 4px' }}
              >
                复制
              </Button>
            </Space>
          </Space>
        </List.Item>
      )}
    />
  )
}
