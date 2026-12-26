const SPOILER_KEY = 'diceframe_spoiler'

function parseExtensions(raw: unknown): Record<string, unknown> {
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    return { ...(raw as Record<string, unknown>) }
  }
  if (typeof raw === 'string' && raw.trim()) {
    try {
      const decoded = JSON.parse(raw)
      if (decoded && typeof decoded === 'object' && !Array.isArray(decoded)) {
        return { ...(decoded as Record<string, unknown>) }
      }
    } catch { /* ignore invalid JSON */ }
  }
  return {}
}

function splitTerms(value: unknown): string[] {
  return String(value || '')
    .replace(/，/g, ',')
    .split(',')
    .map(s => s.trim())
    .filter(Boolean)
}

export function extractSpoilerDraftFields(record: Record<string, unknown>): Record<string, unknown> {
  const ext = parseExtensions(record.extensions ?? record.extensions_json)
  const sp = (ext[SPOILER_KEY] && typeof ext[SPOILER_KEY] === 'object'
    ? ext[SPOILER_KEY]
    : {}) as Record<string, unknown>
  return {
    spoiler_sealed: Boolean(sp.sealed),
    spoiler_reveal_after_round: Number(sp.reveal_after_round ?? 0) || 0,
    spoiler_required_clues: Array.isArray(sp.required_clues) ? sp.required_clues.join(', ') : String(sp.required_clues || ''),
    spoiler_sealed_terms: Array.isArray(sp.sealed_terms) ? sp.sealed_terms.join(', ') : String(sp.sealed_terms || ''),
    spoiler_public_summary: String(sp.public_summary || ''),
  }
}

export function mergeSpoilerIntoExtensions(draft: Record<string, unknown>): Record<string, unknown> {
  const ext = parseExtensions(draft.extensions ?? draft.extensions_json)
  const sealed = Boolean(draft.spoiler_sealed)
  const revealAfterRound = Math.max(0, Math.floor(Number(draft.spoiler_reveal_after_round) || 0))
  const requiredClues = splitTerms(draft.spoiler_required_clues)
  const sealedTerms = splitTerms(draft.spoiler_sealed_terms)
  const publicSummary = String(draft.spoiler_public_summary || '').trim()
  if (draft.visibility === 'gm' && (sealed || revealAfterRound > 0 || requiredClues.length || sealedTerms.length || publicSummary)) {
    ext[SPOILER_KEY] = {
      sealed,
      reveal_after_round: revealAfterRound,
      required_clues: requiredClues,
      sealed_terms: sealedTerms,
      public_summary: publicSummary,
    }
  } else {
    delete ext[SPOILER_KEY]
  }
  return ext
}
