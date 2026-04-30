import { useRef, useState } from 'react'
import { Spin, Typography } from 'antd'
import { CheckCircleFilled, CloseOutlined, InboxOutlined } from '@ant-design/icons'

interface Props {
  label: string
  required?: boolean
  hint?: string
  accept?: string
  uploadedFile: { id: string; name: string } | null
  onUpload: (file: File) => Promise<void>
  onRemove?: () => void
}

export function CompactUpload({ label, required, hint, accept, uploadedFile, onUpload, onRemove }: Props) {
  const [uploading, setUploading] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  const handleFile = async (file: File) => {
    setUploading(true)
    try { await onUpload(file) } finally { setUploading(false) }
  }

  return (
    <div>
      <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
        {label}
        {required && <span style={{ color: '#ff4d4f' }}> *</span>}
      </Typography.Text>

      {uploadedFile ? (
        <div style={{
          height: 40, padding: '0 10px',
          border: '1px solid #b7eb8f', borderRadius: 6, background: '#f6ffed',
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        }}>
          <span style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
            <CheckCircleFilled style={{ color: '#52c41a', fontSize: 14, flexShrink: 0 }} />
            <Typography.Text style={{ fontSize: 12 }} ellipsis={{ tooltip: uploadedFile.name }}>
              {uploadedFile.name}
            </Typography.Text>
          </span>
          {onRemove && (
            <CloseOutlined
              style={{ fontSize: 12, color: '#8c8c8c', cursor: 'pointer', flexShrink: 0, marginLeft: 8 }}
              onClick={onRemove}
            />
          )}
        </div>
      ) : (
        <div
          onClick={() => !uploading && inputRef.current?.click()}
          onDragOver={e => e.preventDefault()}
          onDrop={e => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) handleFile(f) }}
          style={{
            height: 72, border: '1px dashed #d9d9d9', borderRadius: 6, background: '#fafafa',
            display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
            cursor: uploading ? 'default' : 'pointer', transition: 'border-color 0.2s',
          }}
          onMouseEnter={e => { if (!uploading) e.currentTarget.style.borderColor = '#1677ff' }}
          onMouseLeave={e => { e.currentTarget.style.borderColor = '#d9d9d9' }}
        >
          {uploading ? (
            <Spin size="small" />
          ) : (
            <>
              <InboxOutlined style={{ fontSize: 18, color: '#bfbfbf', marginBottom: 2 }} />
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>点击或拖拽上传</Typography.Text>
              {hint && (
                <Typography.Text type="secondary" style={{ fontSize: 11, marginTop: 1 }}>{hint}</Typography.Text>
              )}
            </>
          )}
        </div>
      )}

      <input
        ref={inputRef}
        type="file"
        accept={accept}
        style={{ display: 'none' }}
        onChange={e => {
          const f = e.target.files?.[0]
          if (f) handleFile(f)
          e.target.value = ''
        }}
      />
    </div>
  )
}
