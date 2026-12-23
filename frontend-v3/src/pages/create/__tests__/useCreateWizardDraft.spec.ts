import { describe, expect, it } from 'vitest'
import { ref, type Ref } from 'vue'
import { buildCreateWizardSnapshot } from '../useCreateWizardDraft'
import type { CreateWizardState } from '../useCreateWizardState'

function fakeState(overrides: Record<string, unknown> = {}): CreateWizardState {
  const store = new Map<string, Ref<unknown>>()
  for (const [key, val] of Object.entries(overrides)) store.set(key, ref(val))
  return new Proxy({} as CreateWizardState, {
    get(_target, key: string) {
      if (!store.has(key)) store.set(key, ref(''))
      return store.get(key)
    },
  })
}

describe('buildCreateWizardSnapshot', () => {
  it('serializes wizard fields in stable order and reacts to nested party edits', () => {
    const state = fakeState({
      step: 1,
      launchMode: 'template',
      selectedRuleId: 'rule-a',
      selectedLorebookIds: ['book-1'],
      party: [{ id: 'seat-1', character_name: 'A', race: '', class: '', background: '', control: 'human' }],
    })

    const first = buildCreateWizardSnapshot(state)
    const parsed = JSON.parse(first) as unknown[]
    expect(parsed[0]).toBe(1)
    expect(parsed[1]).toBe('template')
    expect(parsed[12]).toBe('rule-a')
    expect(parsed[14]).toEqual(['book-1'])

    state.party.value = [{ id: 'seat-1', character_name: 'B', race: '', class: '', background: '', control: 'human' }]
    expect(buildCreateWizardSnapshot(state)).not.toBe(first)
  })
})
