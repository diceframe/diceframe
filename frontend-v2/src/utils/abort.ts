/**
 * True when a rejected request was cancelled through an AbortController.
 * Session switches and KeepAlive deactivation abort in-flight requests; those
 * rejections are expected control flow and must never surface as user errors.
 */
export function isAbortError(error: unknown): boolean {
  return typeof error === 'object'
    && error !== null
    && 'name' in error
    && (error as { name?: unknown }).name === 'AbortError'
}