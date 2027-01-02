import { i18n } from '@/lib/i18n'

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string,
    public retryAfter?: number,
    public data?: Record<string, unknown>,
  ) {
    super(message)
  }
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError && err.code) {
    const localized = i18n.global.t(`apiErrors.${err.code}`)
    if (localized && localized !== `apiErrors.${err.code}`) return String(localized)
  }
  if (err instanceof Error && err.message) return err.message
  if (typeof err === 'string' && err) return err
  return String(i18n.global.t('requestFailed'))
}

function errorText(value: unknown): string {
  if (typeof value === 'string') return value.trim()
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    for (const key of ['message', 'error', 'detail', 'code']) {
      const nested = errorText(record[key])
      if (nested) return nested
    }
  }
  return ''
}

export function parseErrorData(status: number, data: unknown): ApiError {
  let msg = `HTTP ${status}`
  let code: string | undefined
  let retryAfter: number | undefined
  let payload: Record<string, unknown> | undefined
  if (data && typeof data === 'object' && !Array.isArray(data)) {
    const d = data as Record<string, unknown>
    payload = d
    for (const key of ['error', 'detail', 'message']) {
      const text = errorText(d[key])
      if (text) {
        msg = text
        break
      }
    }
    if (typeof d.error_code === 'string' && d.error_code) code = d.error_code
    else if (typeof d.code === 'string' && d.code) code = d.code
    const sec = Number(d.retry_after)
    if (Number.isFinite(sec) && sec > 0) retryAfter = Math.ceil(sec)
  }
  return new ApiError(msg, status, code, retryAfter, payload)
}
