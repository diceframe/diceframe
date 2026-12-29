import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import FieldGmDeadTimes from '../FieldGmDeadTimes.vue'
import { i18n } from '@/lib/i18n'
import type { RulesetDeadTime } from '../deathTimeContract'

function rows(): RulesetDeadTime[] {
  return [
    {
      target_id: 'player:ally',
      name: 'Fallen Ally',
      died_at: null,
      known: false,
      dead_minutes: null,
    },
    {
      target_id: 'player:hero',
      name: 'Hero',
      died_at: 120,
      known: true,
      dead_minutes: 30,
    },
  ]
}

describe('FieldGmDeadTimes', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('lists only dead characters whose death time is unknown', () => {
    const wrapper = mount(FieldGmDeadTimes, { props: { deadTimes: rows() } })

    expect(wrapper.find('[data-testid="field-gm-dead-times"]').exists()).toBe(true)
    expect(wrapper.findAll('[data-testid="dead-time-row"]')).toHaveLength(1)
    expect(wrapper.text()).toContain('Fallen Ally')
    expect(wrapper.text()).not.toContain('Hero')
  })

  it('renders nothing when every death time is already known', () => {
    const wrapper = mount(FieldGmDeadTimes, {
      props: { deadTimes: [rows()[1]!] },
    })

    expect(wrapper.find('[data-testid="field-gm-dead-times"]').exists()).toBe(false)
  })

  it('converts the chosen unit into dead_minutes and keeps an optional note', async () => {
    const wrapper = mount(FieldGmDeadTimes, { props: { deadTimes: rows() } })
    const target = 'player:ally'

    await wrapper.find(`[data-testid="dead-time-amount-${target}"]`).setValue('2')
    await wrapper.find(`[data-testid="dead-time-unit-${target}"]`).setValue('days')
    await wrapper.find(`[data-testid="dead-time-note-${target}"]`).setValue('killed three nights ago')
    await wrapper.find(`[data-testid="dead-time-submit-${target}"]`).trigger('click')

    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'character.death_time.set',
      target_id: target,
      dead_minutes: 2880,
      note: 'killed three nights ago',
    })
  })

  it('does not submit an empty or out-of-range length', async () => {
    const wrapper = mount(FieldGmDeadTimes, { props: { deadTimes: rows() } })
    const target = 'player:ally'
    const submit = wrapper.find(`[data-testid="dead-time-submit-${target}"]`)

    await wrapper.find(`[data-testid="dead-time-amount-${target}"]`).setValue('')
    expect(submit.attributes('disabled')).toBeDefined()
    await submit.trigger('click')
    expect(wrapper.emitted('submit')).toBeUndefined()

    await wrapper.find(`[data-testid="dead-time-amount-${target}"]`).setValue('1001')
    await wrapper.find(`[data-testid="dead-time-unit-${target}"]`).setValue('years')
    expect(submit.attributes('disabled')).toBeDefined()
    await submit.trigger('click')
    expect(wrapper.emitted('submit')).toBeUndefined()
  })

  it('converts years without clamping the value', async () => {
    const wrapper = mount(FieldGmDeadTimes, { props: { deadTimes: rows() } })
    const target = 'player:ally'

    await wrapper.find(`[data-testid="dead-time-amount-${target}"]`).setValue('1')
    await wrapper.find(`[data-testid="dead-time-unit-${target}"]`).setValue('years')
    await wrapper.find(`[data-testid="dead-time-submit-${target}"]`).trigger('click')

    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'character.death_time.set',
      target_id: target,
      dead_minutes: 525600,
    })
  })
})
