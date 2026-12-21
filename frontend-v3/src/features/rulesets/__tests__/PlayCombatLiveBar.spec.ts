import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import PlayCombatLiveBar from '../PlayCombatLiveBar.vue'
import { i18n } from '@/lib/i18n'

function gameplay(extra: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    combat: {
      status: 'active',
      round: 2,
      current_actor_id: 'player:ally',
      actors: [{ actor_id: 'player:ally', name: '阿刃', kind: 'player', hp: 12, max_hp: 18 }],
    },
    ...extra,
  }
}

function mountBar(extra: Record<string, unknown> = {}) {
  return mount(PlayCombatLiveBar, {
    props: { gameplay: gameplay(extra), activeUserId: 'ally' },
  })
}

describe('PlayCombatLiveBar', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('renders ally lines and GM narration in seq order without duplicating speech', () => {
    const wrapper = mountBar({
      combat_transcript: [
        { seq: 3, speaker_id: 'gm', speaker_name: 'GM', kind: 'gm_narration', text: '哥布林扑向法阵。', round: 2 },
        { seq: 1, speaker_id: 'player:ally', speaker_name: '阿刃', kind: 'speech', text: '我来掩护。', round: 2 },
        { seq: 2, speaker_id: 'player:friend', speaker_name: '调调', kind: 'ally_line', text: '先救法师！', round: 2 },
      ],
    })

    const log = wrapper.find('[data-testid="combat-live-transcript"]')
    expect(log.exists()).toBe(true)
    expect(log.attributes('role')).toBe('log')
    const lines = log.findAll(':scope > div')
    expect(lines).toHaveLength(2)
    expect(lines[0]!.text()).toBe('调调：先救法师！')
    expect(lines[1]!.text()).toBe('GM：哥布林扑向法阵。')
    expect(log.text()).not.toContain('我来掩护。')
  })

  it('omits the transcript block when the payload is absent or only holds speech', () => {
    expect(mountBar().find('[data-testid="combat-live-transcript"]').exists()).toBe(false)

    const speechOnly = mountBar({
      combat_transcript: [
        { seq: 1, speaker_id: 'player:ally', speaker_name: '阿刃', kind: 'speech', text: '我来掩护。', round: 2 },
      ],
    })
    expect(speechOnly.find('[data-testid="combat-live-transcript"]').exists()).toBe(false)
  })

  it('keeps the twelve most recent non-speech lines', () => {
    const transcript = Array.from({ length: 14 }, (_, index) => ({
      seq: 14 - index,
      speaker_id: 'player:friend',
      speaker_name: '调调',
      kind: 'ally_line',
      text: `第${14 - index}句`,
      round: 2,
    }))
    const lines = mountBar({ combat_transcript: transcript })
      .findAll('[data-testid="combat-live-transcript"] > div')
    expect(lines).toHaveLength(12)
    expect(lines[0]!.text()).toBe('调调：第3句')
    expect(lines[11]!.text()).toBe('调调：第14句')
  })

  it('shows the latest defense badge from damage events and omits it otherwise', () => {
    const badge = (extra: Record<string, unknown>) =>
      mountBar({ recent_combat_events: extra.events }).find('[data-testid="combat-defense-badge"]')

    expect(badge({
      events: [
        { type: 'resource.changed', resource: 'hp', delta: -4, resistance: 'statblock:resist' },
        { type: 'resource.changed', resource: 'hp', delta: -4, resisted: true, resistance: 'statblock:immune' },
      ],
    }).text()).toBe('完全无效（免疫）')

    expect(badge({
      events: [{ type: 'resource.changed', resource: 'hp', delta: -4, resistance: 'statblock:vulnerable' }],
    }).text()).toBe('效果拔群（易伤）')

    expect(badge({
      events: [
        { type: 'resource.changed', resource: 'hp', delta: -4, resistance: 'item_resistance:cloak' },
        { type: 'resource.changed', resource: 'hp', delta: -4 },
      ],
    }).text()).toBe('效果不佳（抗性）')

    expect(badge({ events: [{ type: 'resource.changed', resource: 'hp', delta: -4 }] }).exists()).toBe(false)
    expect(badge({ events: [] }).exists()).toBe(false)
  })
})
