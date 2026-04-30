import { useEffect, useState } from 'react'
import { Button, Checkbox, Collapse, Input, Select, Space, Spin, Typography, message } from 'antd'
import { DownOutlined } from '@ant-design/icons'
import type { Language } from '../../types'
import type { ImageGenModel } from '../../types/textToImage'
import { CompactUpload } from '../common/CompactUpload'
import { ParamsPanel } from '../text-to-image/ParamsPanel'
import { BatchSidebar } from './BatchSidebar'
import { languagesService } from '../../services/languages'
import { uploadsService } from '../../services/uploads'
import { titleGenService } from '../../services/titleGen'
import { useTitleGenStore } from '../../store/titleGenStore'
import type { BatchSummary } from '../../types'

// Default prompt mirrors the key technical requirements in PROMPT_TEMPLATE.
// Users can read and modify this as the extra_prompt appended to the system prompt.
const DEFAULT_PROMPT =
  `Heavy BOLD letterforms, hard crisp edges, substantial visual mass
No drop shadow, no outer glow, no backing plate or brush stroke
Centered composition, fills 85–95% of frame width`

interface LanguageEntry {
  checked: boolean
  text: string
}

interface Props {
  batches: BatchSummary[]
  currentBatchId: string | null
  batchesLoading: boolean
  onBatchCreated: (batchId: string) => void
  onSelectBatch: (batchId: string) => void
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

export function CreateForm({ batches, currentBatchId, batchesLoading, onBatchCreated, onSelectBatch }: Props) {
  // --- model ---
  const [models, setModels] = useState<ImageGenModel[]>([])
  const [selectedVendor, setSelectedVendor] = useState('')
  const [selectedModel, setSelectedModel] = useState<ImageGenModel | null>(null)
  const [params, setParams] = useState<Record<string, number | string>>({})

  // --- uploads ---
  const [styleUpload, setStyleUpload] = useState<{ id: string; name: string } | null>(null)
  const [posterUpload, setPosterUpload] = useState<{ id: string; name: string } | null>(null)

  // --- prompt & languages ---
  const [extraPrompt, setExtraPrompt] = useState(DEFAULT_PROMPT)
  const [languages, setLanguages] = useState<Language[]>([])
  const [langEntries, setLangEntries] = useState<Record<string, LanguageEntry>>({})
  const [langLoading, setLangLoading] = useState(true)
  const [highlightedWords, setHighlightedWords] = useState('')

  // --- history toggle ---
  const [historyOpen, setHistoryOpen] = useState(false)

  // --- submit ---
  const [loading, setLoading] = useState(false)

  const { addBatch } = useTitleGenStore()

  // load models + languages on mount
  useEffect(() => {
    titleGenService.listModels().then((list) => {
      setModels(list)
      if (list.length > 0) selectModel(list[0], list)
    }).catch(() => {})

    languagesService.list().then((langs) => {
      setLanguages(langs)
      const entries: Record<string, LanguageEntry> = {}
      langs.forEach((l) => { entries[l.code] = { checked: false, text: '' } })
      setLangEntries(entries)
      setLangLoading(false)
    }).catch(() => setLangLoading(false))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function selectModel(model: ImageGenModel, allModels: ImageGenModel[]) {
    setSelectedVendor(model.vendor)
    setSelectedModel(model)
    const defaults: Record<string, number | string> = {}
    model.params.forEach((p) => { defaults[p.name] = p.default })
    setParams(defaults)
    // If vendor changed, keep first model of that vendor selected
    const vendorModels = allModels.filter((m) => m.vendor === model.vendor)
    if (!vendorModels.find((m) => m.id === model.id)) {
      selectModel(vendorModels[0], allModels)
    }
  }

  const vendors = Array.from(new Set(models.map((m) => m.vendor)))
  const vendorLabels: Record<string, string> = { openai: 'OpenAI', dashscope: '阿里云百炼' }
  const vendorModels = models.filter((m) => m.vendor === selectedVendor)

  const handleVendorChange = (vendor: string) => {
    const first = models.find((m) => m.vendor === vendor)
    if (first) selectModel(first, models)
  }

  const handleModelChange = (modelId: string) => {
    const m = models.find((m) => m.id === modelId)
    if (m) selectModel(m, models)
  }

  const handleParamChange = (name: string, value: number | string) => {
    setParams((prev) => ({ ...prev, [name]: value }))
  }

  // uploads
  const handleStyleUpload = async (file: File) => {
    const upload = await uploadsService.upload(file, 'reference_style')
    setStyleUpload({ id: upload.id, name: file.name })
    message.success('样式参考图已上传')
  }

  const handlePosterUpload = async (file: File) => {
    const upload = await uploadsService.upload(file, 'poster_base')
    setPosterUpload({ id: upload.id, name: file.name })
    message.success('海报底图已上传')
  }

  // language entry toggles
  const toggleLang = (code: string, checked: boolean) =>
    setLangEntries((prev) => ({ ...prev, [code]: { ...prev[code], checked } }))

  const setLangText = (code: string, text: string) =>
    setLangEntries((prev) => ({ ...prev, [code]: { ...prev[code], text } }))

  // submit
  const handleSubmit = async () => {
    if (!styleUpload) { message.error('请上传样式参考图'); return }

    const selectedLangs = Object.entries(langEntries)
      .filter(([, e]) => e.checked && e.text.trim())
      .map(([code, e]) => ({
        language: code,
        target_text: e.text.trim(),
        extra_prompt: extraPrompt.trim(),
        highlighted_words: highlightedWords.trim() || undefined,
        batch_size: typeof params.n === 'number' ? params.n : Number(params.n ?? 1),
        model: selectedModel?.id ?? 'dall-e-3',
      }))

    if (selectedLangs.length === 0) { message.error('请至少选择一种语言并填写文案'); return }

    setLoading(true)
    try {
      const batchId = crypto.randomUUID()
      const response = await titleGenService.createBatch({
        batch_id: batchId,
        style_upload_id: styleUpload.id,
        poster_upload_id: posterUpload?.id,
        languages: selectedLangs,
      })
      addBatch({
        batch_id: batchId,
        created_at: new Date().toISOString(),
        status: 'pending',
        language_count: response.tasks.length,
        done_count: 0,
      })
      onBatchCreated(batchId)
      setHistoryOpen(true)
      message.success(`已提交 ${response.tasks.length} 种语言的生成任务`)
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { message?: string } } })?.response?.data?.message
      message.error(msg || '提交失败，请重试')
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      {/* ── 模型 ── */}
      <SectionDivider label="模型" />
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
          value={selectedModel?.id}
          onChange={handleModelChange}
          style={{ width: '100%' }}
          options={vendorModels.map((m) => ({ value: m.id, label: m.display_name }))}
        />
      </Space>

      {selectedModel && (selectedModel.params ?? []).length > 0 && (
        <div style={{ marginTop: 10 }}>
          <ParamsPanel
            params={selectedModel.params}
            values={params}
            onChange={handleParamChange}
          />
        </div>
      )}

      {/* ── 参考素材 ── */}
      <SectionDivider label="参考素材" />
      <Space direction="vertical" style={{ width: '100%' }} size={10}>
        <CompactUpload
          label="样式参考图"
          required
          accept="image/png,image/jpeg,image/webp"
          hint="PNG / JPG / WEBP"
          uploadedFile={styleUpload}
          onUpload={handleStyleUpload}
          onRemove={() => setStyleUpload(null)}
        />
        <CompactUpload
          label="海报底图（可选，提供后自动合成）"
          accept="image/png,image/jpeg,image/webp"
          hint="提供后启用 Edit 合成模式"
          uploadedFile={posterUpload}
          onUpload={handlePosterUpload}
          onRemove={() => setPosterUpload(null)}
        />
      </Space>

      {/* ── 提示词 ── */}
      <SectionDivider label="提示词" />
      <Typography.Text type="secondary" style={{ fontSize: 11, display: 'block', marginBottom: 4 }}>
        系统将自动完成风格探针和排版规格，以下追加额外约束
      </Typography.Text>
      <Input.TextArea
        rows={4}
        value={extraPrompt}
        onChange={(e) => setExtraPrompt(e.target.value)}
        style={{ fontSize: 13, resize: 'vertical' }}
      />

      {/* ── 语种与文案 ── */}
      <SectionDivider label="语种与文案" />
      {langLoading ? (
        <div style={{ textAlign: 'center', padding: '12px 0' }}><Spin size="small" /></div>
      ) : (
        <Space direction="vertical" style={{ width: '100%' }} size={6}>
          {languages.map((lang) => (
            <div key={lang.code} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Checkbox
                checked={langEntries[lang.code]?.checked ?? false}
                onChange={(e) => toggleLang(lang.code, e.target.checked)}
                style={{ flexShrink: 0, minWidth: 76 }}
              >
                <Typography.Text style={{ fontSize: 12 }}>{lang.display_name}</Typography.Text>
              </Checkbox>
              <Input
                size="small"
                placeholder="填写文案"
                value={langEntries[lang.code]?.text ?? ''}
                onChange={(e) => setLangText(lang.code, e.target.value)}
                disabled={!langEntries[lang.code]?.checked}
                dir={lang.direction}
                onFocus={() => { if (!langEntries[lang.code]?.checked) toggleLang(lang.code, true) }}
              />
            </div>
          ))}
        </Space>
      )}

      {/* ── 高级设置 ── */}
      <Collapse ghost style={{ marginTop: 12 }}>
        <Collapse.Panel header={<Typography.Text type="secondary" style={{ fontSize: 12 }}>高级设置</Typography.Text>} key="adv">
          <div>
            <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
              重点词（逗号分隔）
            </Typography.Text>
            <Input
              placeholder="如：LOVE, HEART"
              value={highlightedWords}
              onChange={(e) => setHighlightedWords(e.target.value)}
            />
          </div>
        </Collapse.Panel>
      </Collapse>

      {/* ── 生成按钮 ── */}
      <Button
        type="primary"
        block
        size="large"
        loading={loading}
        disabled={!styleUpload}
        onClick={handleSubmit}
        style={{ marginTop: 16 }}
      >
        开始生成
      </Button>

      {/* ── 历史批次（折叠） ── */}
      <div style={{ margin: '16px -16px 0', borderTop: '1px solid #f0f0f0' }}>
        <div
          onClick={() => setHistoryOpen(!historyOpen)}
          style={{
            display: 'flex', justifyContent: 'space-between', alignItems: 'center',
            padding: '10px 16px', cursor: 'pointer',
          }}
        >
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            历史批次{batches.length > 0 ? `（${batches.length}）` : ''}
          </Typography.Text>
          <DownOutlined
            style={{ fontSize: 10, color: '#8c8c8c', transition: 'transform 0.2s', transform: historyOpen ? 'rotate(180deg)' : 'none' }}
          />
        </div>
        {historyOpen && (
          <BatchSidebar
            batches={batches}
            currentBatchId={currentBatchId}
            loading={batchesLoading}
            onSelect={onSelectBatch}
          />
        )}
      </div>
    </>
  )
}
