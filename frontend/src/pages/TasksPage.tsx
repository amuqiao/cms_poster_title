import { useEffect, useState } from 'react'
import { Table, Tag, Typography, Empty } from 'antd'
import { useNavigate } from 'react-router-dom'
import { tasksService } from '../services/tasks'
import type { TaskSummary } from '../types'

const statusColors: Record<string, string> = {
  pending: 'default',
  running: 'processing',
  done: 'success',
  failed: 'error',
}

const statusLabels: Record<string, string> = {
  pending: '排队中',
  running: '进行中',
  done: '完成',
  failed: '失败',
}

export function TasksPage() {
  const [tasks, setTasks] = useState<TaskSummary[]>([])
  const [loading, setLoading] = useState(true)
  const navigate = useNavigate()

  useEffect(() => {
    tasksService.list()
      .then((data) => setTasks(data.items))
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [])

  const columns = [
    {
      title: '类型',
      dataIndex: 'type',
      key: 'type',
      render: (v: string) => v === 'title_gen' ? '[海报标题生成]' : v,
    },
    {
      title: '批次 ID',
      dataIndex: 'batch_id',
      key: 'batch_id',
      render: (v: string) => v?.slice(0, 8),
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      render: (s: string) => <Tag color={statusColors[s] ?? 'default'}>{statusLabels[s] ?? s}</Tag>,
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      key: 'created_at',
      render: (v: string) => new Date(v).toLocaleString('zh-CN'),
    },
  ]

  return (
    <div style={{ padding: 24 }}>
        <Typography.Title level={3}>全局任务中心</Typography.Title>
        {tasks.length === 0 && !loading ? (
          <Empty description="暂无任务" />
        ) : (
          <Table
            rowKey="id"
            columns={columns}
            dataSource={tasks}
            loading={loading}
            pagination={{ pageSize: 20 }}
            onRow={(record) => ({
              onClick: () => {
                if (record.batch_id) {
                  navigate(`/title-gen?batch_id=${record.batch_id}`)
                }
              },
              style: { cursor: 'pointer' },
            })}
          />
        )}
    </div>
  )
}
