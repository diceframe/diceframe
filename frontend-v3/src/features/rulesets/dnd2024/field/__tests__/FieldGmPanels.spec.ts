import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { i18n } from '@/lib/i18n'
import Dnd2024FieldPanel from '../Dnd2024FieldPanel.vue'
import FieldGmFacts from '../FieldGmFacts.vue'
import FieldGmOverride from '../FieldGmOverride.vue'
import type {
  RulesetGmOverrideAction,
  RulesetSceneFacts,
} from '../gmFieldContract'

const availableActions = vi.fn()

vi.mock('@/api/modules/rulesetGameplay', () => ({
  rulesetGameplayApi: {
    availableActions: (...args: unknown[]) => availableActions(...args),
    submitIntent: vi.fn(),
  },
}))

const FACTS: RulesetSceneFacts = {
  scene_id: 'hall',
  label: 'Hall',
  facts: {
    ambient_light: { level: 'dim', visibility: 'public' },
    light_sources: {
      'torch-1': {
        id: 'torch-1', label: 'Torch', radius_ft: 20, level: 'bright', visibility: 'public',
      },
    },
    discovery_dc: { dc: 15, reason: 'locked vault', visibility: 'gm' },
    special_senses: {
      'player:hero:darkvision': {
        actor_id: 'player:hero', code: 'darkvision', range_ft: 60, visibility: 'public',
      },
    },
  },
}

const OVERRIDE: RulesetGmOverrideAction = {
  type: 'gm_spell_override',
  actor_id: 'player:gm',
  expected_version: 3,
  spells: [
    { spell_ref: 'spell:zone_of_truth', name: 'Zone of Truth', level: 2, casting_time: 'Action', ritual: false },
    { spell_ref: 'spell:water_walk', name: 'Water Walk', level: 3, casting_time: 'Action or Ritual', ritual: true },
  ],
  actors: [{ actor_id: 'player:hero', name: 'Hero' }],
}

describe('FieldGmFacts', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('lists the active scene facts and emits set/clear intents', async () => {
    const wrapper = mount(FieldGmFacts, {
      props: {
        sceneFacts: FACTS,
        actors: [{ actor_id: 'player:hero', name: 'Hero' }],
      },
    })
    const text = wrapper.text()
    expect(text).toContain('Hall')
    expect(text).toContain('微光')
    expect(text).toContain('Torch')
    expect(text).toContain('DC 15')
    expect(text).toContain('player:hero · darkvision')

    const selects = wrapper.findAll('select')
    await selects[2]!.setValue('dark')
    await wrapper.find('[data-testid="field-gm-facts-set"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'scene.fact.set',
      scene_id: 'hall',
      fact: { kind: 'ambient_light', level: 'dark', visibility: 'public' },
    })

    await wrapper.find('[data-testid="field-gm-facts-clear"]').trigger('click')
    expect(wrapper.emitted('submit')?.[1]?.[0]).toEqual({
      type: 'scene.fact.clear',
      scene_id: 'hall',
      fact_kind: 'ambient_light',
    })
  })

  it('shows the empty hint when the scene has no facts', () => {
    const wrapper = mount(FieldGmFacts, {
      props: { sceneFacts: { scene_id: 'current', label: '', facts: {} } },
    })
    expect(wrapper.find('[data-testid="field-gm-facts-empty"]').exists()).toBe(true)
  })

  it('treats an empty number input as missing, not as zero', async () => {
    const wrapper = mount(FieldGmFacts, {
      props: { sceneFacts: { scene_id: 'hall', label: 'Hall', facts: {} } },
    })
    await wrapper.findAll('select')[0]!.setValue('discovery_dc')
    const numbers = wrapper.findAll('input[type="number"]')
    expect(numbers.length).toBe(1)
    await numbers[0]!.setValue('12')
    const reason = wrapper.findAll('input').find(row => row.attributes('type') !== 'number')
    expect(reason).toBeTruthy()
    await reason!.setValue('locked vault')
    const button = wrapper.find('[data-testid="field-gm-facts-set"]')
    expect(button.attributes('disabled')).toBeUndefined()
    await numbers[0]!.setValue('')
    expect(button.attributes('disabled')).toBeDefined()
  })
})

describe('FieldGmOverride', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('emits a cast_spell override intent with the chosen spell and reason', async () => {
    const wrapper = mount(FieldGmOverride, { props: { action: OVERRIDE } })
    const text = wrapper.text()
    expect(text).toContain('Zone of Truth')
    expect(text).toContain('Lv.2')
    const submit = wrapper.find('[data-testid="gm-override-submit"]')
    expect(submit.attributes('disabled')).toBeDefined()

    await wrapper.find('[data-testid="gm-override-reason"]').setValue('table ruling')
    await submit.trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:hero',
      spell_ref: 'spell:zone_of_truth',
      slot_level: 2,
      gm_override: true,
      reason: 'table ruling',
    })
  })

  it('falls back to the spell level when the slot field is cleared', async () => {
    const wrapper = mount(FieldGmOverride, { props: { action: OVERRIDE } })
    await wrapper.find('[data-testid="gm-override-slot"]').setValue('')
    await wrapper.find('[data-testid="gm-override-reason"]').setValue('table ruling')
    await wrapper.find('[data-testid="gm-override-submit"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({
      type: 'cast_spell',
      spell_ref: 'spell:zone_of_truth',
      slot_level: 2,
    })
  })
})

describe('Dnd2024FieldPanel GM sections', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    availableActions.mockReset()
    availableActions.mockResolvedValue({
      gameplay: { state_version: 3, adjudications: [], scene_facts: FACTS },
      available_actions: [OVERRIDE],
    })
  })

  it('renders the GM facts and override sections only for the GM', async () => {
    const gm = mount(Dnd2024FieldPanel, {
      props: { gameKey: 'g1', actorId: 'gm', isGm: true },
    })
    await flushPromises()
    expect(gm.find('[data-testid="field-gm-facts"]').exists()).toBe(true)
    expect(gm.find('[data-testid="field-gm-override"]').exists()).toBe(true)

    const player = mount(Dnd2024FieldPanel, {
      props: { gameKey: 'g1', actorId: 'hero', isGm: false },
    })
    await flushPromises()
    expect(player.find('[data-testid="field-gm-facts"]').exists()).toBe(false)
    expect(player.find('[data-testid="field-gm-override"]').exists()).toBe(false)
  })
})
