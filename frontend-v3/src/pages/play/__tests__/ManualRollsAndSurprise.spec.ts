import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { i18n } from '@/i18n'
import CharacterBatchBar from '@/pages/characters/CharacterBatchBar.vue'
import EncounterSurpriseSection from '@/features/rulesets/dnd2024/combat/EncounterSurpriseSection.vue'
import PlayCombatLiveBar from '@/features/rulesets/PlayCombatLiveBar.vue'

describe('CharacterBatchBar & EncounterSurpriseSection', () => {
  it('emits share and unshare events when cards are selected', async () => {
    const wrapper = mount(CharacterBatchBar, {
      props: { selectedCount: 3 },
      global: { plugins: [createPinia(), i18n] },
    })
    await wrapper.get('[data-testid="batch-share-enable"]').trigger('click')
    await wrapper.get('[data-testid="batch-share-disable"]').trigger('click')
    expect(wrapper.emitted('share')).toHaveLength(1)
    expect(wrapper.emitted('unshare')).toHaveLength(1)
  })

  it('toggles surprised actor ids and reveals reason input via defineModel', async () => {
    const wrapper = mount(EncounterSurpriseSection, {
      props: {
        actorIds: [],
        reason: '',
        targets: [
          { id: 'player:u1', label: 'Aria' },
          { id: 'enemy:goblin_1', label: 'Goblin' },
        ],
      },
      global: { plugins: [createPinia(), i18n] },
    })
    const checkboxes = wrapper.findAll('input[type="checkbox"]')
    expect(checkboxes).toHaveLength(2)
    await checkboxes[0]!.trigger('change')
    expect(wrapper.emitted('update:actorIds')?.[0]).toEqual([['player:u1']])
  })

  it('renders combat transcript non-speech lines and defense badges in PlayCombatLiveBar', () => {
    const wrapper = mount(PlayCombatLiveBar, {
      props: {
        activeUserId: 'u1',
        gameplay: {
          combat: { status: 'active', round: 2, current_actor_id: 'player:u1', actors: [{ actor_id: 'player:u1', name: 'Aria', kind: 'player', hp: 18, max_hp: 20 }] },
          combat_transcript: [
            { seq: 1, speaker_id: 'player:u1', speaker_name: 'Aria', kind: 'speech', text: 'Hidden speech', round: 2 },
            { seq: 2, speaker_id: 'player:u2', speaker_name: 'Borin', kind: 'ally_line', text: 'Watch your flank!', round: 2 },
            { seq: 3, speaker_id: 'gm', speaker_name: 'GM', kind: 'gm_narration', text: 'Sparks scatter across the stone.', round: 2 },
          ],
          recent_combat_events: [
            { type: 'resource.changed', resource: 'hp', delta: -4, resistance: 'statblock:immune:fire' },
          ],
        },
      },
      global: { plugins: [createPinia(), i18n] },
    })
    const log = wrapper.get('[data-testid="combat-live-transcript"]').text()
    expect(log).not.toContain('Hidden speech')
    expect(log).toContain('Watch your flank!')
    expect(log).toContain('Sparks scatter across the stone.')
    expect(wrapper.get('[data-testid="combat-defense-badge"]').text().length).toBeGreaterThan(0)
  })
})
