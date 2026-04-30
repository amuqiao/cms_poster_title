import { useEffect, useState } from 'react'
import { Image, Skeleton } from 'antd'
import { useAuthStore } from '../../store/authStore'

interface Props {
  url: string
  alt?: string
  style?: React.CSSProperties
}

export function AuthImage({ url, alt, style }: Props) {
  const { accessToken } = useAuthStore()
  const [blobUrl, setBlobUrl] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!accessToken) return
    let objectUrl: string | null = null

    fetch(url, { headers: { Authorization: `Bearer ${accessToken}` } })
      .then((r) => r.blob())
      .then((blob) => {
        objectUrl = URL.createObjectURL(blob)
        setBlobUrl(objectUrl)
      })
      .catch(() => {})
      .finally(() => setLoading(false))

    return () => {
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [url, accessToken])

  if (loading) return <Skeleton.Image style={{ width: '100%', height: 200, ...style }} active />
  if (!blobUrl) return null

  return (
    <Image
      src={blobUrl}
      alt={alt}
      style={{ maxWidth: '100%', maxHeight: 200, objectFit: 'contain', ...style }}
    />
  )
}
