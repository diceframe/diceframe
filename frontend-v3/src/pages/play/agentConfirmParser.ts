export interface AgentConfirmPayload {
  ok?: boolean
  error?: string
  result?: {
    ok?: boolean
    error?: string
    [key: string]: unknown
  }
  [key: string]: unknown
}

function tryParseJson(raw: string): Record<string, unknown> | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  try {
    const parsed = JSON.parse(trimmed)
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null
  } catch {
    return null
  }
}

/**
 * Parses `/assistant/agent/confirm` responses, supporting both direct JSON payloads
 * and `text/event-stream` SSE blocks (`event: confirm_result` / `event: error`).
 */
export function parseAgentConfirmResponse(rawText: string, fallbackError: string): AgentConfirmPayload {
  const direct = tryParseJson(rawText)
  if (direct) return direct as AgentConfirmPayload

  const normalized = rawText.replace(/\r\n/g, '\n')
  const blocks = normalized.split(/\n{2,}/)
  let confirmPayload: AgentConfirmPayload | null = null
  let fallbackDataPayload: AgentConfirmPayload | null = null
  let errorPayload: Record<string, unknown> | null = null
  let sawDone = false

  for (const block of blocks) {
    const lines = block.split('\n').map(line => line.trim()).filter(Boolean)
    if (!lines.length) continue
    let eventName = ''
    const dataLines: string[] = []
    for (const line of lines) {
      if (line.startsWith(':')) continue
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim())
      }
    }
    const dataText = dataLines.join('\n').trim()
    if (!dataText) continue
    if (eventName === 'done' || dataText === 'complete') {
      sawDone = true
      continue
    }
    const parsed = tryParseJson(dataText)
    if (!parsed) continue
    if (eventName === 'error') {
      errorPayload = parsed
    } else if (eventName === 'confirm_result') {
      confirmPayload = parsed as AgentConfirmPayload
    } else if ('ok' in parsed || 'result' in parsed) {
      fallbackDataPayload = parsed as AgentConfirmPayload
    }
  }

  if (errorPayload) {
    const msg = String(errorPayload.error || errorPayload.message || fallbackError)
    throw new Error(msg)
  }
  if (confirmPayload) return confirmPayload
  if (fallbackDataPayload) return fallbackDataPayload
  if (sawDone) return { ok: true }
  throw new Error(fallbackError)
}
