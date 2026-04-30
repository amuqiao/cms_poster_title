import { Button, Space, Tooltip, Typography, Upload } from 'antd'
import { InboxOutlined } from '@ant-design/icons'
import type { ImageGenModel } from '../../types/textToImage'
import { ModelSelector } from './ModelSelector'
import { ParamsPanel } from './ParamsPanel'

interface Props {
  models: ImageGenModel[]
  selectedModel: ImageGenModel | null
  prompt: string
  params: Record<string, number | string>
  refUploadId: string | null
  submitting: boolean
  onPromptChange: (v: string) => void
  onModelChange: (modelId: string, model: ImageGenModel) => void
  onParamChange: (name: string, value: number | string) => void
  onRefImageUpload: (file: File) => Promise<void>
  onRefImageRemove: () => void
  onSubmit: () => void
}

function SectionDivider({ label }: { label: string }) {
  return (
    <div style={{ margin: '14px -16px 10px', padding: '0 16px', borderTop: '1px solid #f0f0f0', paddingTop: 12 }}>
      <Typography.Text type="secondary" style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: 0.5 }}>
        {label}
      </Typography.Text>
    </div>
  )
}

export function GenerateForm({
  models,
  selectedModel,
  prompt,
  params,
  submitting,
  onPromptChange,
  onModelChange,
  onParamChange,
  onRefImageUpload,
  onRefImageRemove,
  onSubmit,
}: Props) {
  const supportsEdit = selectedModel?.supports_edit ?? false

  const handleUpload = async (file: File): Promise<boolean> => {
    await onRefImageUpload(file)
    return false
  }

  return (
    <Space direction="vertical" style={{ width: '100%' }} size={0}>
      {/* 提示词 */}
      <div>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>提示词</Typography.Text>
        <textarea
          rows={4}
          value={prompt}
          onChange={(e) => onPromptChange(e.target.value)}
          placeholder="描述你想生成的图像..."
          style={{
            width: '100%', marginTop: 4, padding: '4px 8px',
            borderRadius: 6, border: '1px solid #d9d9d9',
            resize: 'vertical', fontFamily: 'inherit', fontSize: 13,
            boxSizing: 'border-box',
          }}
        />
      </div>

      {/* 模型 */}
      {models.length > 0 && selectedModel && (
        <>
          <SectionDivider label="模型" />
          <ModelSelector
            models={models}
            selectedModelId={selectedModel.id}
            onChange={onModelChange}
          />
        </>
      )}

      {/* 参数 */}
      {selectedModel && (selectedModel.params ?? []).length > 0 && (
        <>
          <SectionDivider label="参数" />
          <ParamsPanel
            params={selectedModel.params ?? []}
            values={params}
            onChange={onParamChange}
          />
        </>
      )}

      {/* 参考图（Edit 模式） */}
      <SectionDivider label="参考图" />
      <Tooltip title={!supportsEdit ? '当前模型不支持参考图' : undefined}>
        <span style={{ display: 'block' }}>
          <Upload.Dragger
            accept="image/*"
            disabled={!supportsEdit}
            maxCount={1}
            beforeUpload={(file) => { handleUpload(file); return false }}
            onRemove={() => { onRefImageRemove(); return true }}
            style={{ opacity: supportsEdit ? 1 : 0.45 }}
          >
            <p className="ant-upload-drag-icon" style={{ margin: '4px 0' }}>
              <InboxOutlined style={{ fontSize: 20 }} />
            </p>
            <p className="ant-upload-text" style={{ fontSize: 12, margin: '2px 0' }}>
              {supportsEdit ? '点击或拖拽上传参考图' : '当前模型不支持'}
            </p>
            <p className="ant-upload-hint" style={{ fontSize: 11 }}>Edit 模式可用</p>
          </Upload.Dragger>
        </span>
      </Tooltip>

      {/* 生成 */}
      <Button
        type="primary"
        block
        size="large"
        loading={submitting}
        disabled={!prompt.trim() || !selectedModel}
        onClick={onSubmit}
        style={{ marginTop: 14 }}
      >
        生成
      </Button>
    </Space>
  )
}
