import { Empty } from 'antd'
import { JobResultCard } from '../common/JobResultCard'
import type { JobResultItem } from '../common/JobResultCard'
import type { ImageGenTask } from '../../types/textToImage'

interface Props {
  task: ImageGenTask | null
  expectedCount: number
}

export function ResultGallery({ task, expectedCount }: Props) {
  if (!task) {
    return (
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%' }}>
        <Empty description="提交任务后结果将在此显示" image={Empty.PRESENTED_IMAGE_SIMPLE} />
      </div>
    )
  }

  const items: JobResultItem[] = task.results.map((r) => ({
    orderIndex: r.order_index,
    primaryUrl: r.url,
    primaryFilename: `image_${r.id.slice(0, 8)}.png`,
  }))

  return (
    <JobResultCard
      status={task.status}
      results={items}
      expectedCount={expectedCount}
      errorMessage={task.error}
      variant="standalone"
    />
  )
}
