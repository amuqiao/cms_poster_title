import { Select, Space, Typography } from 'antd'
import type { ImageGenModel } from '../../types/textToImage'

interface Props {
  models: ImageGenModel[]
  selectedModelId: string
  onChange: (modelId: string, model: ImageGenModel) => void
}

const vendorLabels: Record<string, string> = {
  openai: 'OpenAI',
  dashscope: '阿里云百炼',
}

export function ModelSelector({ models, selectedModelId, onChange }: Props) {
  const vendors = Array.from(new Set(models.map((m) => m.vendor)))

  const selectedModel = models.find((m) => m.id === selectedModelId)
  const selectedVendor = selectedModel?.vendor ?? vendors[0] ?? ''

  const vendorModels = models.filter((m) => m.vendor === selectedVendor)

  const handleVendorChange = (vendor: string) => {
    const first = models.find((m) => m.vendor === vendor)
    if (first) onChange(first.id, first)
  }

  const handleModelChange = (modelId: string) => {
    const model = models.find((m) => m.id === modelId)
    if (model) onChange(modelId, model)
  }

  return (
    <Space direction="vertical" style={{ width: '100%' }} size={4}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>厂商</Typography.Text>
      <Select
        value={selectedVendor}
        onChange={handleVendorChange}
        style={{ width: '100%' }}
        options={vendors.map((v) => ({ value: v, label: vendorLabels[v] ?? v }))}
      />
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>模型</Typography.Text>
      <Select
        value={selectedModelId}
        onChange={handleModelChange}
        style={{ width: '100%' }}
        options={vendorModels.map((m) => ({ value: m.id, label: m.display_name }))}
      />
    </Space>
  )
}
