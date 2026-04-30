import { InputNumber, Select, Space, Typography } from 'antd'
import type { ModelParam } from '../../types/textToImage'

interface Props {
  params: ModelParam[]
  values: Record<string, number | string>
  onChange: (name: string, value: number | string) => void
}

export function ParamsPanel({ params, values, onChange }: Props) {
  if (params.length === 0) return null

  return (
    <Space direction="vertical" style={{ width: '100%' }} size={4}>
      {params.map((param) => (
        <div key={param.name}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {param.label}
          </Typography.Text>
          {param.type === 'integer' ? (
            <InputNumber
              min={param.min}
              max={param.max}
              value={values[param.name] as number}
              onChange={(v) => v !== null && onChange(param.name, v)}
              style={{ width: '100%', marginTop: 2 }}
            />
          ) : (
            <Select
              value={values[param.name] as string}
              onChange={(v) => onChange(param.name, v)}
              style={{ width: '100%', marginTop: 2 }}
              options={(param.options ?? []).map((o) => ({ value: o, label: o }))}
            />
          )}
        </div>
      ))}
    </Space>
  )
}
