import type {
  SSEStatusChangeData,
  SSEResultReadyData,
  SSETaskDoneData,
  SSETaskFailedData,
} from '../types'

export interface SSEHandlers {
  onStatusChange?: (data: SSEStatusChangeData) => void
  onResultReady?: (data: SSEResultReadyData) => void
  onTaskDone?: (data: SSETaskDoneData) => void
  onTaskFailed?: (data: SSETaskFailedData) => void
  onError?: (error: Error) => void
}

export function createSSEConnection(
  url: string,
  token: string,
  handlers: SSEHandlers
): () => void {
  const controller = new AbortController()

  ;(async () => {
    try {
      const response = await fetch(url, {
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: 'text/event-stream',
        },
        signal: controller.signal,
      })

      if (!response.ok || !response.body) {
        handlers.onError?.(new Error(`SSE connection failed: ${response.status}`))
        return
      }

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() ?? ''

        let eventType = ''
        let dataStr = ''

        for (const line of lines) {
          if (line.startsWith('event: ')) {
            eventType = line.slice(7).trim()
          } else if (line.startsWith('data: ')) {
            dataStr = line.slice(6).trim()
          } else if (line === '') {
            if (eventType && dataStr) {
              try {
                const data = JSON.parse(dataStr)
                switch (eventType) {
                  case 'status_change':
                    handlers.onStatusChange?.(data)
                    break
                  case 'result_ready':
                    handlers.onResultReady?.(data)
                    break
                  case 'task_done':
                    handlers.onTaskDone?.(data)
                    break
                  case 'task_failed':
                    handlers.onTaskFailed?.(data)
                    break
                }
              } catch {
                // ignore parse errors
              }
            }
            eventType = ''
            dataStr = ''
          }
        }
      }
    } catch (err) {
      if (err instanceof Error && err.name !== 'AbortError') {
        handlers.onError?.(err)
      }
    }
  })()

  return () => controller.abort()
}
