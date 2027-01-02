import { describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import { rulesetGameplayApi, type GameplayResponse } from '@/api/modules/rulesetGameplay'
import { useTurnControl } from './useTurnControl'

vi.mock('@/api/modules/rulesetGameplay', () => ({ rulesetGameplayApi: { submitTurnControl: vi.fn() } }))
vi.mock('@/lib/i18n', () => ({ useAppLocale: () => ({ t: String }) }))
vi.mock('@/stores/useToastStore', () => ({ useToastStore: () => ({ error: vi.fn() }) }))

describe('control response ordering', () => {
  it.each(['version', 'game'])('ignores a stale %s', async (change) => {
    const key = ref('a')
    const response = (version: number) => ({ version, ok: true } as GameplayResponse)
    const live = ref(response(2))
    const scope = effectScope()
    const control = scope.run(() => useTurnControl({ gameKey: () => key.value, gameplayRes: () => live.value }))!
    let resolve!: (value: GameplayResponse) => void
    vi.mocked(rulesetGameplayApi.submitTurnControl).mockImplementationOnce(() => new Promise(r => { resolve = r }))
    const pending = control.runControlCommand('takeover')
    if (change === 'game') key.value = 'b'
    else live.value = response(4)
    await nextTick()
    resolve(response(3))
    await pending
    expect(control.effectiveGameplayRes.value).toEqual(live.value)
    scope.stop()
  })
})
