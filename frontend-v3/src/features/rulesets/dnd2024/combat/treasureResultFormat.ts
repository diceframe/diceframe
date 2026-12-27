import type { GameplayResponse, JsonRecord } from '@/api/modules/rulesetGameplay'

function collectEvents(res: GameplayResponse | JsonRecord | null | undefined): JsonRecord[] {
  if (!res || typeof res !== 'object') return []
  const rec = res as JsonRecord
  const out: JsonRecord[] = []
  const pushList = (val: unknown) => {
    if (!Array.isArray(val)) return
    for (const item of val) {
      if (item && typeof item === 'object') out.push(item as JsonRecord)
    }
  }
  pushList(rec.events)
  const batch = rec.event_batch as JsonRecord | undefined
  pushList(batch?.events)
  const result = rec.result as JsonRecord | undefined
  pushList(result?.events)
  const gameplay = rec.gameplay as JsonRecord | undefined
  pushList(gameplay?.recent_combat_events)
  pushList(rec.recent_combat_events)
  return out
}

export function formatTreasureResultPayload(payload: unknown): string {
  if (typeof payload === 'string') return payload.trim()
  if (!payload || typeof payload !== 'object') return ''
  const rec = payload as JsonRecord
  const parts: string[] = []
  const coins = rec.coins as JsonRecord | undefined
  if (coins && typeof coins === 'object' && coins.amount !== undefined) {
    parts.push(`${coins.amount} ${String(coins.unit || 'gp')}`)
  } else if (typeof rec.coins_gp === 'number') {
    parts.push(`${rec.coins_gp} gp`)
  }
  if (Array.isArray(rec.items)) {
    for (const item of rec.items) {
      if (typeof item === 'string' && item.trim()) {
        parts.push(item.trim())
      } else if (item && typeof item === 'object') {
        const itemRec = item as JsonRecord
        const label = String(itemRec.label || itemRec.name || itemRec.item_ref || '').trim()
        const qty = Number(itemRec.quantity ?? itemRec.qty ?? 1)
        if (label) parts.push(qty > 1 ? `${label} ×${qty}` : label)
      }
    }
  }
  for (const key of ['summary', 'text', 'description', 'name', 'label'] as const) {
    const val = rec[key]
    if (typeof val === 'string' && val.trim() && !parts.includes(val.trim())) {
      parts.push(val.trim())
    }
  }
  return parts.length ? parts.join(' · ') : JSON.stringify(rec)
}

export function extractTreasureRollResult(res: GameplayResponse | JsonRecord | null | undefined): string {
  const events = collectEvents(res)
  const rolled = [...events].reverse().find(ev => String(ev.type || '').endsWith('treasure.rolled'))
  if (rolled) {
    const formatted = formatTreasureResultPayload(rolled.result ?? rolled)
    if (formatted) return formatted
  }
  if (res && typeof res === 'object') {
    const rec = res as JsonRecord
    if (rec.treasure_result) return formatTreasureResultPayload(rec.treasure_result)
    const result = rec.result as JsonRecord | undefined
    if (result && (result.coins !== undefined || result.coins_gp !== undefined || result.items !== undefined)) {
      return formatTreasureResultPayload(result)
    }
  }
  return ''
}
