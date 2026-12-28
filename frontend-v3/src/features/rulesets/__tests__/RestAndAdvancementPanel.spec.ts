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

  it('loads ritual_options with character revision, leveled_spells with long_rest_replace, string land terrain, short recovery, spell study, and Book of Shadows on short rest', async () => {
    const caster = seat()
    ;(caster.character_sheet as Record<string, unknown>).ruleset_revision = 6
    vi.spyOn(rulesetGameplayApi, 'ritualOptions').mockResolvedValue({
      ok: true,
      ritual_options: [{ resource_id: 'magical_cunning', minutes: 1, uses_left: 1, regain: 2 }],
    })
    vi.spyOn(rulesetGameplayApi, 'spellOptions').mockResolvedValue({
      ok: true,
      spells: {
        policy: { long_rest_replace: 1 },
        prepared_capacity: 2,
        prepared_spell_refs: ['spell:bless', 'spell:cure_wounds'],
        leveled_spells: [
          { ref: 'spell:bless', name: 'Bless', level: 1 },
          { ref: 'spell:cure_wounds', name: 'Cure Wounds', level: 1 },
          { ref: 'spell:shield_of_faith', name: 'Shield of Faith', level: 1 },
        ],
      },
    })
    vi.spyOn(rulesetGameplayApi, 'restOptions').mockResolvedValue({
      ok: true,
      rest_options: {
        land_terrain: { current: '', options: ['arid', 'polar'], required: true },
        short_recovery: [
          {
            resource_id: 'arcane_recovery',
            mode: 'spell_slots',
            budget: 2,
            uses_left: 1,
            slots: [{ level: 1, expended: 2, maximum: 4 }],
          },
        ],
        free_cast: [
          {
            slot_id: 'spell_mastery_1',
            spell_level: 1,
            spell_name: 'Shield',
            options: [{ ref: 'spell:misty_step', name: 'Misty Step', level: 2 }],
          },
        ],
        book_of_shadows: {
          cantrip_count: 1,
          ritual_count: 1,
          options: {
            cantrips: [{ ref: 'spell:guidance', name: 'Guidance' }],
            rituals: [{ ref: 'spell:detect_magic', name: 'Detect Magic' }],
          },
        },
      },
    })
    const performRitual = vi.spyOn(rulesetGameplayApi, 'performRitual').mockResolvedValue({ ok: true })
    const submitRest = vi.spyOn(rulesetGameplayApi, 'submitRest').mockResolvedValue({ ok: true })

    const wrapper = mount(RestAndAdvancementPanel, {
      props: { gameKey: 'g1', ruleId: 'game_rule', players: [caster], activeUserId: 'u1', isGm: false },
    })
    await flushPromises()

    // Short rest renders short_recovery and Book of Shadows
    expect(wrapper.find('[data-testid="rest-short-recovery"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="book-of-shadows"]').exists()).toBe(true)
    await wrapper.find('[data-testid="recovery-slot-inc-arcane_recovery-1"]').trigger('click')
    const submitBtn = wrapper.findAll('button').find(b => b.text().includes('短休') && b.classes().some(c => c.includes('btn') || true))
    expect(submitBtn).toBeTruthy()
    await wrapper.findAll('button').find(b => b.text().includes('执行仪式') || b.text().includes('Perform'))!.trigger('click')
    await flushPromises()
    expect(performRitual).toHaveBeenCalledWith('g1', 'u1', expect.objectContaining({
      resource_id: 'magical_cunning',
      expected_revision: 6,
    }))

    // Switch to long rest: check string[] land terrain, leveled_spells with swap limit 1, and free_cast study
    const longTab = wrapper.findAll('button').find(b => b.text().trim() === '长休')!
    await longTab.trigger('click')
    await flushPromises()

    const terrainSelect = wrapper.find('[data-testid="rest-land-terrain-select"]')
    expect(terrainSelect.exists()).toBe(true)
    expect(terrainSelect.text()).toContain('arid')
    expect(terrainSelect.text()).toContain('polar')
    await terrainSelect.setValue('arid')

    // Swap limit is 1: removing Bless works, removing Cure Wounds is blocked
    const blessBtn = wrapper.findAll('button').find(b => b.text().includes('Bless'))!
    const cureBtn = wrapper.findAll('button').find(b => b.text().includes('Cure Wounds'))!
    const shieldBtn = wrapper.findAll('button').find(b => b.text().includes('Shield of Faith'))!
    await blessBtn.trigger('click')
    await cureBtn.trigger('click')
    await shieldBtn.trigger('click')

    // Free cast study
    await wrapper.find('[data-testid="rest-study-slot"]').setValue('spell_mastery_1')
    await flushPromises()
    await wrapper.find('[data-testid="rest-study-spell"]').setValue('spell:misty_step')

    const longSubmit = wrapper.findAll('button').filter(b => b.text().includes('长休')).at(-1)!
    await longSubmit.trigger('click')
    await flushPromises()
    expect(submitRest).toHaveBeenCalledWith(
      'g1', 'u1', 'long', {}, 6, expect.any(String),
      expect.objectContaining({
        landTerrain: 'arid',
        freeCast: { spell_mastery_1: 'spell:misty_step' },
        preparedSpells: { prepared_spell_refs: ['spell:cure_wounds', 'spell:shield_of_faith'] },
      }),
    )
    wrapper.unmount()
  })
})
