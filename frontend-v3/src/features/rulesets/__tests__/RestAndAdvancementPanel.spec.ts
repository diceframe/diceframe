import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RestAndAdvancementPanel from '../RestAndAdvancementPanel.vue'
import { rulesetGameplayApi } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { PlayerSeat } from '@/api/types'

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}))

function seat() {
  return {
    user_id: 'u1',
    character_name: 'Aria',
    character_sheet: {
      level: 4,
      hp: 20,
      max_hp: 28,
      race: 'Human',
      class: 'Fighter',
      resources: { hp: 20, max_hp: 28 },
      ruleset_character: {
        locale: 'zh-CN',
        level: 4,
        build: { level: 4 },
        rule_binding: { rule_id: 'dnd2024_srd' },
        resources: { hp: 20, max_hp: 28 },
        abilities: { str: 16, dex: 12, con: 14, int: 10, wis: 10, cha: 10 },
        derived: { armor_class: 16, max_hp: 28 },
      },
    },
  } as unknown as PlayerSeat
}

describe('RestAndAdvancementPanel advancement entry', () => {
  let fetchMock: ReturnType<typeof vi.fn>

  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
    vi.spyOn(rulesetGameplayApi, 'restOptions').mockResolvedValue({})
    vi.spyOn(rulesetGameplayApi, 'ritualOptions').mockResolvedValue({})
    vi.spyOn(rulesetGameplayApi, 'spellOptions').mockResolvedValue({})
    fetchMock = vi.fn(async () => new Response(JSON.stringify({
      ok: false,
      contract_version: 1,
      error_code: 'invalid_request',
    }), { status: 422, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('opens the workbench host with the seat target and explicit rule id', async () => {
    const wrapper = mount(RestAndAdvancementPanel, {
      props: {
        gameKey: 'g1',
        ruleId: 'game_rule',
        players: [seat()],
        activeUserId: 'u1',
      },
      attachTo: document.body,
    })
    await flushPromises()
    const openButton = wrapper.find('[data-testid="open-advancement-modal"]')
    expect(openButton.attributes('disabled')).toBeUndefined()
    await openButton.trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalled()
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toContain('/api/rules/game_rule/workbench/plan')
    const body = JSON.parse(String(init.body)) as Record<string, unknown>
    expect(body.mode).toBe('advancement')
    expect(body.target).toEqual({ kind: 'seat', game_key: 'g1', user_id: 'u1' })
    expect(body.target_level).toBe(5)
    wrapper.unmount()
  })

  it('hides the advancement entry for a non-authoritative sheet', async () => {
    const legacy = {
      user_id: 'u2',
      character_name: 'Legacy',
      character_sheet: { level: 4, hp: 20, max_hp: 28, race: 'Human', class: 'Fighter' },
    } as unknown as PlayerSeat
    const wrapper = mount(RestAndAdvancementPanel, {
      props: {
        gameKey: 'g1',
        ruleId: 'game_rule',
        players: [legacy],
        activeUserId: 'u2',
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="open-advancement-modal"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
