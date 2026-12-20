import { getCurrentScope, onScopeDispose, reactive, ref, watch, type Ref } from 'vue'
import type { JsonRecord, SpellPreviewResponse } from '@/api/modules/rulesetGameplay'
import { intentId } from './combatSupport'

export type { SpellPreviewResponse }

export interface SpellPreviewOptions {
  gameKey: Ref<string>
  payload: Ref<JsonRecord | null>
  version: Ref<number>
  enabled: Ref<boolean>
  send: (gameKey: string, intent: JsonRecord) => Promise<SpellPreviewResponse>
  describeError: (cause: unknown) => string
  delay?: number
}

/**
 * Debounced dry-run preview of affected targets with state-version and sequence guards.
 */
export function useSpellPreview(options: SpellPreviewOptions) {
  const { gameKey, payload, version, enabled, send, describeError, delay = 250 } = options
  const affected = ref<string[]>([])
  const error = ref('')
  const loading = ref(false)
  let timer: ReturnType<typeof setTimeout> | null = null
  let sequence = 0

  function clear(): void {
    affected.value = []
    error.value = ''
    loading.value = false
  }

  function cancel(): void {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
  }

  async function run(intent: JsonRecord, mine: number): Promise<void> {
    const key = gameKey.value
    const wantVersion = version.value
    try {
      const answer = await send(key, intent)
      if (mine !== sequence || key !== gameKey.value) return
      if (typeof answer.version === 'number' && answer.version !== wantVersion) {
        clear()
        return
      }
      affected.value = answer.ok ? answer.result?.affected ?? [] : []
      error.value = answer.ok ? '' : answer.error || answer.code || ''
    } catch (cause: unknown) {
      if (mine !== sequence || key !== gameKey.value) return
      affected.value = []
      error.value = describeError(cause)
    } finally {
      if (mine === sequence) loading.value = false
    }
  }

  watch(
    [payload, version, enabled],
    () => {
      cancel()
      const mine = ++sequence
      clear()
      const intent = payload.value
      if (!intent || !enabled.value || !gameKey.value) return
      const request: JsonRecord = {
        ...intent,
        preview: true,
        intent_id: intentId(),
        expected_version: version.value,
      }
      loading.value = true
      timer = setTimeout(() => { void run(request, mine) }, delay)
    },
    { immediate: true, deep: true },
  )

  if (getCurrentScope()) {
    onScopeDispose(() => {
      cancel()
      sequence += 1
    })
  }

  return reactive({ affected, error, loading })
}

export type SpellPreview = ReturnType<typeof useSpellPreview>
