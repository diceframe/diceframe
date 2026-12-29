import { computed, ref } from 'vue'
import { errorMessage } from '@/api/client'
import { catalogApi, generationApi } from '@/api/endpoints'
import type { RuleCapabilitiesResponse } from '@/api/modules/catalog'
import type { AiRuleDraftTurn, RuleDraftDiffItem } from '@/api/modules/generation'
import type { RuleSummary } from '@/api/types'
import {
  validateRuleDraftClient,
  type RuleDraftValidationIssue,
} from '@/features/creator/ruleSimulator'
import { useAppLocale } from '@/lib/i18n'

export interface RuleAiChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  changes?: RuleDraftDiffItem[]
  warnings?: string[]
  versionIndex?: number
  error?: boolean
}

function cloneDraft(draft: Record<string, unknown>): Record<string, unknown> {
  return JSON.parse(JSON.stringify(draft)) as Record<string, unknown>
}

export function useRuleAiSession() {
  const { t } = useAppLocale()
  const capabilities = ref<RuleCapabilitiesResponse | null>(null)
  const supportedDiceSystems = ref<string[]>(['d20', 'd100', 'none'])
  const sourceRuleId = ref('')
  const editingRuleId = ref<string | null>(null)
  const messages = ref<RuleAiChatMessage[]>([])
  const versions = ref<Array<Record<string, unknown>>>([])
  const versionCursor = ref(-1)
  const sending = ref(false)
  const saving = ref(false)
  const loadingExisting = ref(false)
  const lastError = ref('')

  let sessionEpoch = 0
  let msgSeq = 0

  const currentDraft = computed<Record<string, unknown> | null>(() => {
    if (versionCursor.value < 0 || versionCursor.value >= versions.value.length) return null
    return versions.value[versionCursor.value] ?? null
  })

  const canUndo = computed(() => versionCursor.value > 0)
  const canRedo = computed(() => versionCursor.value >= 0 && versionCursor.value < versions.value.length - 1)
  const hasDraft = computed(() => Boolean(currentDraft.value && Object.keys(currentDraft.value).length))

  const draftValidationIssues = computed<RuleDraftValidationIssue[]>(() =>
    currentDraft.value ? validateRuleDraftClient(currentDraft.value, capabilities.value) : [],
  )

  const canSend = computed(() => !sending.value && !saving.value
    && !loadingExisting.value && (!editingRuleId.value || hasDraft.value))

  const canSave = computed(() =>
    hasDraft.value
    && !sending.value
    && !saving.value
    && !loadingExisting.value
    && draftValidationIssues.value.length === 0,
  )

  async function loadCapabilities() {
    try {
      const res = await catalogApi.ruleCapabilities()
      capabilities.value = res
      if (Array.isArray(res.supported_dice_system_ids) && res.supported_dice_system_ids.length) {
        supportedDiceSystems.value = res.supported_dice_system_ids
      }
    } catch { /* fallback defaults remain active */ }
  }

  function resetCreate(defaultSourceRuleId: string) {
    sessionEpoch += 1
    editingRuleId.value = null
    sourceRuleId.value = defaultSourceRuleId
    messages.value = []
    versions.value = []
    versionCursor.value = -1
    sending.value = false
    saving.value = false
    loadingExisting.value = false
    lastError.value = ''
  }

  async function resetForExistingRule(rule: RuleSummary, language: string) {
    const myEpoch = ++sessionEpoch
    editingRuleId.value = rule.rule_id
    sourceRuleId.value = String((rule as unknown as Record<string, unknown>).source_rule_id || rule.rule_id)
    messages.value = []
    versions.value = []
    versionCursor.value = -1
    sending.value = false
    saving.value = false
    lastError.value = ''
    loadingExisting.value = true
    try {
      const detail = await catalogApi.ruleDetail(rule.rule_id, language)
      if (myEpoch !== sessionEpoch) return
      if (detail.ok === false || !detail.rule || detail.rule.rule_id !== rule.rule_id) {
        const serverErr = String((detail as Record<string, unknown>).error || '').trim()
        lastError.value = serverErr || t('ruleAiDetailLoadFailed')
        return
      }
      const loaded = cloneDraft(detail.rule)
      if (loaded.custom === false || loaded.readonly === true) {
        editingRuleId.value = null
        sourceRuleId.value = rule.rule_id
        delete loaded.rule_id
        delete loaded.readonly
        loaded.custom = true
        loaded.source_rule_id = rule.rule_id
      }
      versions.value = [loaded]
      versionCursor.value = 0
    } catch (err) {
      if (myEpoch !== sessionEpoch) return
      lastError.value = errorMessage(err)
    } finally {
      if (myEpoch === sessionEpoch) loadingExisting.value = false
    }
  }

  function pushVersion(next: Record<string, unknown>): number {
    const keepCount = versionCursor.value + 1
    const truncated = versions.value.slice(0, keepCount)
    if (keepCount < versions.value.length) {
      messages.value = messages.value.map(m => (
        m.versionIndex !== undefined && m.versionIndex >= keepCount
          ? { ...m, versionIndex: undefined }
          : m
      ))
    }
    truncated.push(cloneDraft(next))
    versions.value = truncated
    versionCursor.value = truncated.length - 1
    return versionCursor.value
  }

  function commitManualVersion(next: Record<string, unknown>) {
    if (currentDraft.value && JSON.stringify(currentDraft.value) === JSON.stringify(next)) {
      return
    }
    pushVersion(next)
  }

  function updateCurrentDraftManually(next: Record<string, unknown>) {
    if (versionCursor.value < 0) {
      pushVersion(next)
      return
    }
    const copy = [...versions.value]
    copy[versionCursor.value] = cloneDraft(next)
    versions.value = copy
  }

  function undo() {
    if (canUndo.value) versionCursor.value -= 1
  }

  function redo() {
    if (canRedo.value) versionCursor.value += 1
  }

  function jumpToVersion(index: number) {
    if (index >= 0 && index < versions.value.length) versionCursor.value = index
  }

  function cancelPending() {
    sessionEpoch += 1
    sending.value = false
    saving.value = false
    loadingExisting.value = false
  }

  async function sendInstruction(prompt: string, language: string): Promise<boolean> {
    const text = prompt.trim()
    if (!text || !canSend.value) return false
    const myEpoch = sessionEpoch
    sending.value = true
    lastError.value = ''

    const history: AiRuleDraftTurn[] = messages.value
      .filter(m => !m.error)
      .slice(-8)
      .map(m => ({ role: m.role, content: m.content }))

    messages.value = [
      ...messages.value,
      { id: `u-${++msgSeq}`, role: 'user', content: text },
    ]

    try {
      const res = await generationApi.aiDraftRule({
        prompt: text,
        source_rule_id: sourceRuleId.value || undefined,
        current_draft: currentDraft.value ? cloneDraft(currentDraft.value) : null,
        history,
        language,
      })
      if (myEpoch !== sessionEpoch) return false
      if (!res.ok || !res.draft_rule) {
        const msg = res.error || t('ruleAiDraftFailedFallback')
        lastError.value = msg
        messages.value = [
          ...messages.value,
          { id: `e-${++msgSeq}`, role: 'assistant', content: msg, error: true },
        ]
        return false
      }
      const nextIdx = pushVersion(res.draft_rule)
      messages.value = [
        ...messages.value,
        {
          id: `a-${++msgSeq}`,
          role: 'assistant',
          content: res.assistant_reply || '',
          changes: res.changes || [],
          warnings: res.warnings || [],
          versionIndex: nextIdx,
        },
      ]
      return true
    } catch (err) {
      if (myEpoch !== sessionEpoch) return false
      const msg = errorMessage(err)
      lastError.value = msg
      messages.value = [
        ...messages.value,
        { id: `e-${++msgSeq}`, role: 'assistant', content: msg, error: true },
      ]
      return false
    } finally {
      if (myEpoch === sessionEpoch) sending.value = false
    }
  }

  async function persistDraft(): Promise<string | null> {
    if (!currentDraft.value || !canSave.value) return null
    const myEpoch = sessionEpoch
    saving.value = true
    lastError.value = ''
    try {
      const payload = cloneDraft(currentDraft.value)
      const fallbackId = `custom_rule_${Date.now().toString(36)}`
      if (editingRuleId.value) {
        payload.rule_id = editingRuleId.value
        const res = await catalogApi.updateRule(editingRuleId.value, payload)
        if (myEpoch !== sessionEpoch) return null
        if (res.ok === false) {
          throw new Error(String((res as Record<string, unknown>).error || 'update_rule_failed'))
        }
        return editingRuleId.value
      }
      const targetId = String(payload.rule_id || fallbackId).replace(/[^A-Za-z0-9_-]/g, '_') || fallbackId
      payload.rule_id = targetId
      payload.source_rule_id = String(payload.source_rule_id || sourceRuleId.value || 'freeform_fantasy')
      const res = await catalogApi.createRule(payload)
      if (myEpoch !== sessionEpoch) return null
      if (res.ok === false) {
        throw new Error(String((res as Record<string, unknown>).error || 'create_rule_failed'))
      }
      return String(res.rule?.rule_id || targetId)
    } catch (err) {
      if (myEpoch === sessionEpoch) lastError.value = errorMessage(err)
      return null
    } finally {
      if (myEpoch === sessionEpoch) saving.value = false
    }
  }

  return {
    capabilities,
    supportedDiceSystems,
    sourceRuleId,
    editingRuleId,
    messages,
    versions,
    versionCursor,
    currentDraft,
    draftValidationIssues,
    canSend,
    canSave,
    canUndo,
    canRedo,
    hasDraft,
    sending,
    saving,
    loadingExisting,
    lastError,
    loadCapabilities,
    resetCreate,
    resetForExistingRule,
    updateCurrentDraftManually,
    commitManualVersion,
    undo,
    redo,
    jumpToVersion,
    cancelPending,
    sendInstruction,
    persistDraft,
  }
}
