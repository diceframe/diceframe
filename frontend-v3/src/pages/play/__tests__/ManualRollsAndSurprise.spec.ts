import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { i18n } from '@/i18n'
import CharacterBatchBar from '@/pages/characters/CharacterBatchBar.vue'
import EncounterSurpriseSection from '@/features/rulesets/dnd2024/combat/EncounterSurpriseSection.vue'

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
})
