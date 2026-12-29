import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { i18n } from '@/lib/i18n'
import Dnd2024FieldPanel from '../Dnd2024FieldPanel.vue'
import FieldWorldEffectForm from '../FieldWorldEffectForm.vue'
import FieldWorldEffects from '../FieldWorldEffects.vue'
import type { RulesetWorldEffectOption, RulesetWorldEffectView } from '../worldEffectContract'

const availableActions = vi.fn()
const submitIntent = vi.fn()

vi.mock('@/api/modules/rulesetGameplay', () => ({
  rulesetGameplayApi: {
    availableActions: (...args: unknown[]) => availableActions(...args),
    submitIntent: (...args: unknown[]) => submitIntent(...args),
  },
}))

const OPTIONS: RulesetWorldEffectOption[] = [
  {
    effect: 'planar_ally',
    spell_ref: 'spell:planar_ally',
    name: 'Planar Ally',
    visibility: 'public',
    target_kind: 'other',
    slot_levels: [],
  },
  {
    effect: 'planar_binding',
    spell_ref: 'spell:planar_binding',
    name: 'Planar Binding',
    visibility: 'public',
    target_kind: 'creature',
    slot_levels: [5, 6, 7, 8, 9],
  },
  {
    effect: 'imprisonment',
    spell_ref: 'spell:imprisonment',
    name: 'Imprisonment',
    visibility: 'gm',
    target_kind: 'creature',
    slot_levels: [],
  },
]

const VIEW: RulesetWorldEffectView = {
  effects: [
    {
      effect_id: 'sa_1:we:0',
      effect: 'planar_binding',
      spell_ref: 'spell:planar_binding',
      spell_name: 'Planar Binding',
      source: 'cast',
      visibility: 'public',
      status: 'active',
      duration_kind: 'timed',
      created_at_minute: 10,
      expires_at_minute: 1450,
      slot_level: 7,
      declarations: [{ kind: 'creature', label: '被缚的大法师' }],
    },
    {
      effect_id: 'manual:intent-2',
      effect: 'imprisonment',
      spell_ref: 'spell:imprisonment',
      spell_name: 'Imprisonment',
      source: 'gm',
      visibility: 'gm',
      status: 'active',
      duration_kind: 'until_dispelled',
      created_at_minute: 20,
    },
    {
      effect_id: 'manual:intent-1',
      effect: 'planar_ally',
      spell_ref: 'spell:planar_ally',
      spell_name: 'Planar Ally',
      source: 'gm',
      visibility: 'public',
      status: 'ended',
      duration_kind: 'until_cleared',
      created_at_minute: 5,
      ended_at_minute: 100,
      end_reason: 'cleared',
    },
  ],
  options: OPTIONS,
}

describe('FieldWorldEffects', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('lists records with status, duration and source, and emits clear for the GM', async () => {
    const wrapper = mount(FieldWorldEffects, {
      props: { worldEffects: VIEW, isGm: true },
    })
    const text = wrapper.text()
    expect(text).toContain('Planar Binding')
    expect(text).toContain('Imprisonment')
    expect(text).toContain('施法登记')
    expect(text).toContain('手动登记')
    expect(text).toContain('生效中')
    expect(text).toContain('已结束')
    expect(text).toContain('到期：第 1450 分钟')
    expect(text).toContain('直至解除')
    expect(text).toContain('已清除')
    expect(wrapper.find('[data-testid="field-world-effect-declarations"]').text()).toContain('被缚的大法师')
    expect(wrapper.find('[data-testid="field-world-effect-slot"]').text()).toContain('7 环')

    const clearButtons = wrapper.findAll('[data-testid="field-world-effect-clear"]')
    expect(clearButtons).toHaveLength(2)
    await clearButtons[0]!.trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'world_effect.clear',
      effect_id: 'sa_1:we:0',
    })
    expect(wrapper.find('[data-testid="field-world-effect-form"]').exists()).toBe(true)
  })

  it('keeps players read-only and hides GM-only records', () => {
    const wrapper = mount(FieldWorldEffects, {
      props: { worldEffects: VIEW, isGm: false },
    })
    const text = wrapper.text()
    expect(text).toContain('Planar Binding')
    expect(text).not.toContain('Imprisonment')
    expect(wrapper.findAll('[data-testid="field-world-effect-clear"]')).toHaveLength(0)
    expect(wrapper.find('[data-testid="field-world-effect-form"]').exists()).toBe(false)
  })

  it('shows an empty state when no records exist', () => {
    const wrapper = mount(FieldWorldEffects, {
      props: { worldEffects: { effects: [], options: [] }, isGm: true },
    })
    expect(wrapper.find('[data-testid="field-world-effects-empty"]').exists()).toBe(true)
  })
})

describe('FieldWorldEffectForm', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('emits a world_effect.set payload with defaults and overrides', async () => {
    const wrapper = mount(FieldWorldEffectForm, { props: { options: OPTIONS } })
    const selects = wrapper.findAll('select')
    expect(selects).toHaveLength(2)

    await selects[0]!.setValue('planar_binding')
    await flushPromises()
    const afterSlots = wrapper.findAll('select')
    expect(afterSlots).toHaveLength(3)
    await afterSlots[2]!.setValue('7')
    const inputs = wrapper.findAll('input')
    await inputs[0]!.setValue('被缚的大法师')
    await inputs[1]!.setValue('1440')
    await wrapper.find('[data-testid="field-world-effect-set"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'world_effect.set',
      world_effect: {
        effect: 'planar_binding',
        visibility: 'public',
        label: '被缚的大法师',
        slot_level: 7,
        duration_minutes: 1440,
      },
    })

    await wrapper.findAll('select')[0]!.setValue('imprisonment')
    await flushPromises()
    const locked = wrapper.findAll('select')
    expect(locked).toHaveLength(2)
    await wrapper.find('[data-testid="field-world-effect-set"]').trigger('click')
    expect(wrapper.emitted('submit')?.[1]?.[0]).toEqual({
      type: 'world_effect.set',
      world_effect: {
        effect: 'imprisonment',
        visibility: 'gm',
        label: '被缚的大法师',
      },
    })
  })

  it('refuses a non-integer or out-of-range duration', async () => {
    const wrapper = mount(FieldWorldEffectForm, { props: { options: OPTIONS } })
    const duration = wrapper.find('input[type="number"]')
    const submit = wrapper.find('[data-testid="field-world-effect-set"]')
    for (const bad of ['0', '527041', '1.5']) {
      await duration.setValue(bad)
      expect(submit.attributes('disabled')).toBeDefined()
      await submit.trigger('click')
    }
    expect(wrapper.emitted('submit')).toBeUndefined()
    await duration.setValue('1440')
    expect(submit.attributes('disabled')).toBeUndefined()
  })
})

describe('Dnd2024FieldPanel world effects', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    availableActions.mockReset()
    submitIntent.mockReset()
    submitIntent.mockResolvedValue({ ok: true })
  })

  it('renders world effects for the GM even when no field actions are available', async () => {
    availableActions.mockResolvedValue({
      gameplay: {
        state_version: 4,
        adjudications: [],
        scene_facts: { scene_id: 'current', label: '', facts: {} },
        world_effects: VIEW,
      },
      available_actions: [],
    })
    const gm = mount(Dnd2024FieldPanel, {
      props: { gameKey: 'g1', actorId: 'gm', isGm: true },
    })
    await flushPromises()
    expect(gm.find('[data-testid="field-world-effects"]').exists()).toBe(true)
    expect(gm.text()).toContain('Planar Binding')

    await gm.find('[data-testid="field-world-effect-clear"]').trigger('click')
    await flushPromises()
    expect(submitIntent).toHaveBeenCalledTimes(1)
    const [gameKey, payload] = submitIntent.mock.calls[0] as [string, Record<string, unknown>]
    expect(gameKey).toBe('g1')
    expect(payload.type).toBe('world_effect.clear')
    expect(payload.effect_id).toBe('sa_1:we:0')

    const player = mount(Dnd2024FieldPanel, {
      props: { gameKey: 'g1', actorId: 'hero', isGm: false },
    })
    await flushPromises()
    expect(player.find('[data-testid="field-world-effects"]').exists()).toBe(true)
    expect(player.find('[data-testid="field-world-effect-clear"]').exists()).toBe(false)
    expect(player.find('[data-testid="field-world-effect-form"]').exists()).toBe(false)
  })
})
