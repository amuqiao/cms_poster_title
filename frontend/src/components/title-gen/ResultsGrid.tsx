import { Col, Empty, Row, Typography } from 'antd'
import { JobResultCard } from '../common/JobResultCard'
import type { JobResultItem } from '../common/JobResultCard'
import type { Task, TaskResult } from '../../types'

interface Props {
  tasks: Task[]
  languageNames: Record<string, string>
  onRetry: (taskId: string) => void
}

function toJobResultItems(results: TaskResult[], displayName: string): JobResultItem[] {
  const map = new Map<number, { composite?: TaskResult; transparent?: TaskResult }>()
  for (const r of results) {
    const entry = map.get(r.order_index) ?? {}
    if (r.result_type === 'composite_jpg') entry.composite = r
    else if (r.result_type === 'transparent_png') entry.transparent = r
    map.set(r.order_index, entry)
  }

  return Array.from(map.entries())
    .sort(([a], [b]) => a - b)
    .map(([idx, { composite, transparent }]) => {
      const primary = composite ?? transparent!
      const hasSecondary = !!composite && !!transparent

      return {
        orderIndex: idx,
        primaryUrl: primary.url,
        primaryLabel: composite ? '下载合成图' : '透明 PNG',
        primaryFilename: composite
          ? `${displayName}_composite_${idx}.jpg`
          : `${displayName}_transparent_${idx}.png`,
        ...(hasSecondary
          ? {
              secondaryUrl: transparent!.url,
              secondaryLabel: '透明 PNG',
              secondaryFilename: `${displayName}_transparent_${idx}.png`,
            }
          : {}),
      }
    })
}

export function ResultsGrid({ tasks, languageNames, onRetry }: Props) {
  if (tasks.length === 0) {
    return <Empty description="暂无生成结果" style={{ marginTop: 60 }} />
  }

  return (
    <div>
      <Typography.Title level={4} style={{ marginBottom: 16 }}>
        生成结果（{tasks.filter((t) => t.status === 'done').length}/{tasks.length} 完成）
      </Typography.Title>
      <Row gutter={[16, 16]}>
        {tasks.map((task) => {
          const displayName = languageNames[task.language] ?? task.language
          return (
            <Col xs={24} sm={12} xl={8} key={task.task_id}>
              <JobResultCard
                label={displayName}
                status={task.status}
                results={toJobResultItems(task.results ?? [], displayName)}
                errorMessage={task.error_message}
                onRetry={() => onRetry(task.task_id)}
                variant="card"
              />
            </Col>
          )
        })}
      </Row>
    </div>
  )
}
