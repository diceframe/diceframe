export interface StoryRecapResponse {
  ok?: boolean
  recap?: unknown
  text?: unknown
}

/** Extract recap prose from either the structured `recap` card or legacy text fields. */
export function extractStoryRecapText(payload: StoryRecapResponse | null | undefined): string {
  const recap = payload?.recap
  if (typeof recap === 'string') return recap.trim()
  if (recap && typeof recap === 'object') {
    const text = (recap as Record<string, unknown>).text
    if (typeof text === 'string' && text.trim()) return text.trim()
  }
  return typeof payload?.text === 'string' ? payload.text.trim() : ''
}
