import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import FieldSpellText from '../FieldSpellText.vue'
import FieldAdjudications from '../FieldAdjudications.vue'
import { i18n } from '@/lib/i18n'
import type { RulesetAdjudication, RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'

function pendingItem(): RulesetAdjudication {
  return {
    adjudication_id: 'sa_1',
    status: 'pending',
    actor_id: 'player:hero',
    spell_ref: 'spell:identify',
    spell_name: 'Identify',
    level: 1,
    slot_level: 1,
    ritual: false,
    target_ids: [],
    declarations: [{ kind: 'object', label: 'locket' }],
    auto_facts: [],
    created_at_minute: 1,
    description: 'You touch the object and learn its properties.',
    casting_time: '1 minute or Ritual',
    range_text: 'Touch',
    duration: 'Instantaneous',
    concentration: false,
    components: ['V', 'S', 'M'],
    material_text: 'a pearl worth 100+ GP',
    hint: 'Reply with what the spell reveals about the object.',
    material_check: 'needs_gm',
    actions: { resolve: { type: 'spell.adjudication.resolve', adjudication_id: 'sa_1' } },
  }
}

describe('FieldSpellText', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('shows spell text, metadata and the adjudication note for any field spell row', () => {
    const spell: RulesetCombatSpell = {
      spell_ref: 'spell:identify',
      name: 'Identify',
      level: 1,
      casting_time: '1 minute or Ritual',
      range_text: 'Touch',
      duration: 'Instantaneous',
      components: ['V', 'S', 'M'],
      material_text: 'a pearl worth 100+ GP',
      description: 'You touch the object and learn its properties.',
      school: 'divination',
      concentration: false,
      ritual: true,
      adjudication: true,
      needs_gm_reply: true,
      target_kind: 'object',
      required_targets: true,
      available_slot_levels: [0, 1],
    }
    const wrapper = mount(FieldSpellText, { props: { spell } })
    expect(wrapper.find('[data-testid="field-spell-text"]').exists()).toBe(true)
    const text = wrapper.text()
    expect(text).toContain('Identify')
    expect(text).toContain('Lv.1')
    expect(text).toContain('预言')
    expect(text).toContain('仪式')
    expect(text).toContain('1 minute or Ritual')
    expect(text).toContain('Touch')
    expect(text).toContain('a pearl worth 100+ GP')
    expect(text).toContain('You touch the object and learn its properties.')
    expect(text).toContain('需 GM 答复')
    expect(text).toContain('提交后由 GM 用自己的话答复')
  })

  it('labels an auto-fact-only adjudication spell as auto-settled', () => {
    const spell: RulesetCombatSpell = {
      spell_ref: 'spell:light',
      name: 'Light',
      level: 0,
      adjudication: true,
      needs_gm_reply: false,
      target_kind: 'object',
      required_targets: true,
      available_slot_levels: [0],
      description: 'You touch one object and cause it to shed bright light.',
      concentration: false,
    }
    const wrapper = mount(FieldSpellText, { props: { spell } })
    const text = wrapper.text()
    expect(text).toContain('自动结算')
    expect(text).toContain('无需 GM 答复')
    expect(text).not.toContain('提交后由 GM 用自己的话答复')
  })
})

describe('FieldAdjudications', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('shows the GM briefing, material warning and sends free-text replies', async () => {
    const wrapper = mount(FieldAdjudications, {
      props: { adjudications: [pendingItem()], isGm: true },
    })
    const card = wrapper.find('[data-testid="adjudication-gm-card"]')
    expect(card.exists()).toBe(true)
    const text = card.text()
    expect(text).toContain('Identify')
    expect(text).toContain('施法者: player:hero')
    expect(text).toContain('You touch the object and learn its properties.')
    expect(text).toContain('Reply with what the spell reveals about the object.')
    expect(text).toContain('locket')
    expect(text).toContain('a pearl worth 100+ GP')
    expect(wrapper.find('[data-testid="adjudication-material-warning"]').exists()).toBe(true)

    await wrapper.find('[data-testid="adjudication-answer-sa_1"]').setValue('A pearl-handled wand.')
    await wrapper.find('[data-testid="adjudication-submit-sa_1"]').trigger('click')
    expect(wrapper.emitted('resolve')?.[0]).toEqual([
      { adjudication_id: 'sa_1', text: 'A pearl-handled wand.' },
    ])
  })

  it('lets the GM submit a blank reply and lists resolved entries without actions', () => {
    const resolved: RulesetAdjudication = {
      ...pendingItem(),
      adjudication_id: 'sa_2',
      status: 'resolved',
      resolved_at_minute: 3,
      text: '',
    }
    const wrapper = mount(FieldAdjudications, {
      props: { adjudications: [pendingItem(), resolved], isGm: true },
    })
    expect(wrapper.findAll('[data-testid="adjudication-gm-card"]').length).toBe(1)
    const resolvedCard = wrapper.find('[data-testid="adjudication-gm-resolved"]')
    expect(resolvedCard.exists()).toBe(true)
    expect(resolvedCard.text()).toContain('GM 已处理（未补充文字）')
    expect(wrapper.find('[data-testid="adjudication-submit-sa_2"]').exists()).toBe(false)
  })

  it('shows players only their own status and GM answer, without hint or material advisory', () => {
    const resolved: RulesetAdjudication = {
      ...pendingItem(),
      adjudication_id: 'sa_2',
      status: 'resolved',
      resolved_at_minute: 3,
      text: 'A pearl-handled wand.',
    }
    const wrapper = mount(FieldAdjudications, {
      props: { adjudications: [pendingItem(), resolved], isGm: false },
    })
    expect(wrapper.find('[data-testid="field-adjudications-gm"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-testid="adjudication-player-card"]').length).toBe(2)
    const text = wrapper.text()
    expect(text).toContain('待 GM 答复')
    expect(text).toContain('GM 已答复')
    expect(text).toContain('A pearl-handled wand.')
    expect(text).not.toContain('Reply with what the spell reveals about the object.')
    expect(text).not.toContain('材料库存未核对')
    expect(wrapper.findAll('button')).toHaveLength(0)
  })

  it('shows the empty pending state to the GM when there is nothing to answer', () => {
    const wrapper = mount(FieldAdjudications, {
      props: { adjudications: [], isGm: true },
    })
    expect(wrapper.find('[data-testid="field-adjudications"]').exists()).toBe(false)
  })
})
