import { ref } from 'vue'
import { api } from '@/api/client'
import type { RuleDetailResponse, RuleTemplate } from '@/api/types'

/**
 * Loads the active rule's detail with stale-response protection.
 *
 * The detail feeds the legacy character wizard's attribute schema, so a late
 * response must never overwrite a newer rule: every request carries a sequence
 * number and only the newest one may commit. A request for the same
 * (rule, language) that is still in flight is reused instead of being replaced,
 * because bumping the sequence would orphan the response we are waiting for.
 */
export function useRuleDetail() {
  const ruleDetail = ref<RuleTemplate | null>(null)

  let sequence = 0
  let loadedKey = ''
  let inFlight: { key: string; promise: Promise<void> } | null = null

  function keyOf(id: string, language: string): string {
    return `${id}\u0000${language}`
  }

  async function loadRuleDetail(id: string, language: string): Promise<void> {
    const targetId = String(id || '').trim()
    const languageTag = String(language || '').trim()
    if (!targetId) {
      sequence += 1
      inFlight = null
      loadedKey = ''
      ruleDetail.value = null
      return
    }
    const key = keyOf(targetId, languageTag)
    if (inFlight?.key === key) return inFlight.promise
    // Switching rule/language clears the old detail so the wizard takes the
    // pending branch instead of applying the previous rule's attribute schema.
    if (ruleDetail.value?.rule_id !== targetId || loadedKey !== key) {
      ruleDetail.value = null
    }
    const current = ++sequence
    loadedKey = ''
    const promise = (async () => {
      try {
        const rd = await api<RuleDetailResponse>(
          `/rules/${encodeURIComponent(targetId)}?language=${encodeURIComponent(languageTag)}`,
        )
        if (current !== sequence) return
        ruleDetail.value = rd.rule || null
        loadedKey = key
      } catch {
        if (current !== sequence) return
        ruleDetail.value = null
        loadedKey = ''
      } finally {
        if (inFlight?.key === key) inFlight = null
      }
    })()
    inFlight = { key, promise }
    await promise
  }

  return { ruleDetail, loadRuleDetail }
}