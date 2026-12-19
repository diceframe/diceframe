import { getCurrentScope, onScopeDispose, reactive, ref, watch, type Ref } from 'vue'
import type { JsonObject } from '@/api/types'
import { intentId } from '../combatSupport'

export interface SpellPreviewResponse {
  ok: boolean
  preview?: boolean
  version?: number
  code?: string
  error?: string
  result?: { affected?: string[] }
}

export interface SpellPreviewOptions {
  gameKey: Ref<string>
  /** The payload a real cast would send, or `null` when nothing is placeable. */
  payload: Ref<JsonObject | null>
  /** State version the preview must agree with to still mean anything. */
  version: Ref<number>
  /** Drains while a write is in flight; previewing then would race it. */
  enabled: Ref<boolean>
  send: (gameKey: string, intent: JsonObject) => Promise<SpellPreviewResponse>
  describeError: (cause: unknown) => string
  /** Quiet period before asking; the player is usually still moving the point. */
  delay?: number
}

/**
 * "Who would this cast touch" for the open spell card (S0-GEO4 step 3).
 *
 * Three rules, all of them about not showing an answer that has expired:
 *
 * - **The point/fight moved** — every change clears the previous list *before*
 *   the next request goes out, so the board never highlights the last position
 *   while the new one is in flight.
 * - **The state version moved** — the preview is computed against a copy of the
 *   state; if the fight advanced in between, the list belongs to the old one.
 *   The server hands back the version it used, and a mismatch drops it.
 * - **The answer arrived out of order** — a sequence counter, not an abort
 *   controller: an older response is simply ignored. §1 明确"按意图指纹去重，
 *   不做并发竞态"——这里是同一件事：只有最后一次问的算数.
 *
 * It only ever reads `result.affected` (server-named ids). Damage and saves in
 * a preview come from a seeded RNG, so they are not predictions and are
 * deliberately not surfaced (§7.1).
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

  async function run(intent: JsonObject, mine: number): Promise<void> {
    const key = gameKey.value
    const wantVersion = version.value
    try {
      const answer = await send(key, intent)
      if (mine !== sequence || key !== gameKey.value) return
      if (typeof answer.version === 'number' && answer.version !== wantVersion) {
        // 这份名单是对旧局面算的：落点没变，但场上已经有人动了。
        clear()
        return
      }
      affected.value = answer.ok ? answer.result?.affected ?? [] : []
      // Server refusal text goes through the same localization as a thrown
      // request error: the card must not show raw English beside the button.
      error.value = answer.ok ? '' : (answer.error || answer.code ? describeError(answer.error || answer.code) : '')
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
      // 每一次变化都作废在途的那次询问——包括"变没了"这次。序号若只在真正发请求
      // 时递增，那么把卡面关掉/写入开始时早退的那一路不会递增，在途的旧答案回来
      // 时仍然算"最新"，于是金色环又被画回一个已经没有落点的卡上。
      const mine = ++sequence
      // 换落点/换法术/换目标都是另一个问题：旧答案先撤掉。
      clear()
      const intent = payload.value
      if (!intent || !enabled.value || !gameKey.value) return
      // 两个信封字段服务端是必填的（缺 `intent_id` 回 INVALID_INTENT，缺
      // `expected_version` 回"must be an integer"），它们也都在预览的定种里被排除，
      // 所以不影响"同一载荷两次预览一致"。
      const request: JsonObject = {
        ...intent, preview: true, intent_id: intentId(), expected_version: version.value,
      }
      loading.value = true
      timer = setTimeout(() => { void run(request, mine) }, delay)
    },
    { immediate: true, deep: true },
  )

  if (getCurrentScope()) {
    // 卸载后回来的答案没有落点可画：取消定时器并让在途的那次作废。
    onScopeDispose(() => {
      cancel()
      sequence += 1
    })
  }

  return reactive({ affected, error, loading })
}

export type SpellPreview = ReturnType<typeof useSpellPreview>
