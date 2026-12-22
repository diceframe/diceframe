import { nextTick } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AdvancementWorkbenchHost from '../components/AdvancementWorkbenchHost.vue'
import { rulesetGameplayApi } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { harness, makeCommitResult, resetPlanIds } from './helpers'
import { hpRequirement } from './advancementFixtures'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'

const SEAT_TARGET = { kind: 'seat' as const, game_key: 'g1', user_id: 'u1' }

function authoritative(over: Record<string, unknown> = {}): JsonRecord {
  return {
    ruleset_character: {
      locale: 'zh-CN',
      build: { level: 4 },
      rule_binding: { rule_id: 'dnd2024_srd' },
      ...over,
    },
  }
}

function makeApi(targetLevel = 5) {
  const h = harness({
    mode: 'advancement',
    target: SEAT_TARGET,
    targetLevel,
    planRequirements: [hpRequirement()],
    evalOver: { readiness: 'ready', expected_revision: 2, sheet: { sections: [] } },
  })
  return h
}

function hostProps(api: ReturnType<typeof makeApi>['api'], over: Record<string, unknown> = {}) {
  return {
    open: true,
    character: authoritative(),
    ruleId: 'dnd2024_srd',
    gameKey: 'g1',
    userId: 'u1',
    api,
    ...over,
  }
}

function query(testid: string): HTMLElement | null {
  return document.querySelector(`[data-testid="${testid}"]`)
}

function levelCharacter(level: number): JsonRecord {
  return {
    ruleset_character: {
      locale: 'zh-CN',
      build: { level },
      rule_binding: { rule_id: 'dnd2024_srd' },
    },
    level,
  }
}

function cancelButton(): HTMLButtonElement {
  const label = useAppLocale().t('cancel')
  const button = Array.from(document.querySelectorAll('button')).find((item) => item.textContent?.trim() === label)
  if (!button) throw new Error('cancel button not found')
  return button as HTMLButtonElement
}

function pendingAdvancementRow(): JsonRecord {
  return {
    id: 'feat_ref',
    kind: 'single',
    level: 4,
    options: [
      {
        value: 'feat:asi',
        name: 'Ability Score Improvement',
        description: 'Gain +2.',
        available: true,
        ability_increase: { points: 2, allowed: 'any', maximum: 20, pattern: '2_or_1_1', auto: null },
      },
      {
        value: 'feat:resilient',
        name: 'Resilient',
        description: '+1 Constitution.',
        available: true,
        ability_increase: { points: 1, allowed: ['con'], maximum: 20, pattern: '1', auto: { ability: 'con', points: 1 } },
      },
    ],
  }
}

function pendingAbilityRow(): JsonRecord {
  return {
    id: 'ability_score_increases',
    kind: 'ability_increase',
    level: 4,
    total: 2,
    maximum_score: 20,
    allowed: 'any',
    pattern: '2_or_1_1',
    auto: null,
  }
}

describe('AdvancementWorkbenchHost chain', () => {
  beforeEach(() => {
    resetPlanIds()
    useAppLocale().locale.value = 'zh-CN'
    vi.spyOn(rulesetGameplayApi, 'fetchCardPendingChoices').mockResolvedValue({ ok: true, revision: 1, missing: [] })
    vi.spyOn(rulesetGameplayApi, 'completeCardChoices').mockResolvedValue({ ok: true, revision: 1 })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('commits level by level to the target and emits applied once', async () => {
    const h = makeApi(5)
    let commits = 0
    h.api.commit = vi.fn(async (req) => {
      commits += 1
      const level = 4 + commits
      return makeCommitResult(req, { mode: 'advancement', character: levelCharacter(level) })
    })
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 4 } }),
        ruleId: 'dnd2024_srd',
        gameKey: 'g1',
        userId: 'u1',
        api: h.api,
        targetLevel: 6,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(h.planCalls).toHaveLength(1)
    expect(h.planCalls[0]).toMatchObject({ mode: 'advancement', target_level: 5 })
    expect(query('advancement-chain-progress')?.textContent).toContain(
      useAppLocale().t('workbenchAdvancement.chainProgress', { current: 4, target: 6 }),
    )

    ;(query('advancement-commit') as HTMLButtonElement).click()
    await flushPromises()
    await nextTick()
    expect(wrapper.emitted('applied')).toBeUndefined()
    expect(wrapper.emitted('update:open')).toBeUndefined()
    expect(h.planCalls).toHaveLength(2)
    expect(h.planCalls[1]).toMatchObject({ mode: 'advancement', target_level: 6 })
    expect(query('advancement-chain-progress')?.textContent).toContain(
      useAppLocale().t('workbenchAdvancement.chainProgress', { current: 5, target: 6 }),
    )

    ;(query('advancement-commit') as HTMLButtonElement).click()
    await flushPromises()
    await nextTick()
    expect(wrapper.emitted('applied')).toHaveLength(1)
    expect((wrapper.emitted('applied')![0]![0] as JsonRecord).level).toBe(6)
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('emits the latest committed character once when closed mid-chain', async () => {
    const h = makeApi(5)
    h.api.commit = vi.fn(async (req) => makeCommitResult(req, {
      mode: 'advancement',
      character: levelCharacter(5),
    }))
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 4 } }),
        ruleId: 'dnd2024_srd',
        gameKey: 'g1',
        userId: 'u1',
        api: h.api,
        targetLevel: 6,
      },
      attachTo: document.body,
    })
    await flushPromises()
    ;(query('advancement-commit') as HTMLButtonElement).click()
    await flushPromises()
    await nextTick()
    expect(wrapper.emitted('applied')).toBeUndefined()

    cancelButton().click()
    await flushPromises()
    expect(wrapper.emitted('applied')).toHaveLength(1)
    expect((wrapper.emitted('applied')![0]![0] as JsonRecord).level).toBe(5)
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('does not emit applied when closed before any commit', async () => {
    const h = makeApi()
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: hostProps(h.api),
      attachTo: document.body,
    })
    await flushPromises()
    cancelButton().click()
    await flushPromises()
    expect(wrapper.emitted('applied')).toBeUndefined()
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('lets the header selector lower the chain goal below the requested target', async () => {
    const h = makeApi(5)
    h.api.commit = vi.fn(async (req) => makeCommitResult(req, {
      mode: 'advancement',
      character: levelCharacter(5),
    }))
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 4 } }),
        ruleId: 'dnd2024_srd',
        cardId: 'card-1',
        api: h.api,
        targetLevel: 8,
      },
      attachTo: document.body,
    })
    await flushPromises()
    const headerSelect = query('advancement-chain-header')!.querySelector('select') as HTMLSelectElement
    expect(headerSelect.options).toHaveLength(16)
    headerSelect.value = '5'
    headerSelect.dispatchEvent(new Event('change'))
    await nextTick()
    expect(query('advancement-chain-progress')?.textContent).toContain(
      useAppLocale().t('workbenchAdvancement.chainProgress', { current: 4, target: 5 }),
    )
    ;(query('advancement-commit') as HTMLButtonElement).click()
    await flushPromises()
    await nextTick()
    expect(wrapper.emitted('applied')).toHaveLength(1)
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('shows the max-level notice without planning at level 20', async () => {
    const h = makeApi()
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 20 } }),
        ruleId: 'dnd2024_srd',
        gameKey: 'g1',
        userId: 'u1',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(h.planCalls).toHaveLength(0)
    expect(query('advancement-workbench-session')).toBeNull()
    expect(query('advancement-chain-header')).toBeNull()
    expect(query('advancement-host-max-level')?.textContent?.trim()).toBe(
      useAppLocale().t('workbenchAdvancement.maxLevel'),
    )
    wrapper.unmount()
  })

  it('repairs pending advancements and spell picks together', async () => {
    vi.mocked(rulesetGameplayApi.fetchCardPendingChoices).mockResolvedValue({
      ok: true,
      revision: 4,
      missing: [
        pendingAbilityRow(),
        pendingAdvancementRow(),
        { id: 'spellbook_minimum', kind: 'spell_selection', level: 5, expected: 6, actual: 5, reason: 'level 5 needs a larger book' },
        {
          id: 'prepared_spell_count',
          kind: 'spell_selection',
          level: 5,
          expected: 2,
          actual: 1,
          list_key: 'prepared_spell_refs',
          selected_refs: ['spell:light'],
          options: [
            { value: 'spell:light', name: 'Light', level: 0 },
            { value: 'spell:mage_armor', name: 'Mage Armor', level: 1 },
          ],
          reason: 'level 5 expects two prepared spells',
        },
      ],
    })
    const repaired = { ruleset_character: { build: { level: 4 } }, ruleset_revision: 5 }
    vi.mocked(rulesetGameplayApi.completeCardChoices).mockResolvedValue({ ok: true, revision: 5, character: repaired })
    const h = makeApi(5)
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 4 } }),
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(query('advancement-workbench-session')).toBeNull()
    expect(query('advancement-pending-info')?.textContent).toContain('level 5 needs a larger book')
    expect(query('advancement-pending-info')?.textContent).not.toContain('two prepared spells')
    expect(query('advancement-pending-spell-prepared_spell_refs')).not.toBeNull()
    const block = query('advancement-pending-advancement')
    expect(block?.getAttribute('data-level')).toBe('4')
    const button = query('advancement-complete-pending') as HTMLButtonElement
    expect(button.disabled).toBe(true)

    const featSelect = block!.querySelector('select') as HTMLSelectElement
    featSelect.value = 'feat:asi'
    featSelect.dispatchEvent(new Event('change'))
    await flushPromises()
    const strSelect = block!.querySelector('[data-testid="advancement-pending-asi-str"] select') as HTMLSelectElement
    strSelect.value = '2'
    strSelect.dispatchEvent(new Event('change'))
    await flushPromises()
    expect(button.disabled).toBe(true)

    const spellOption = query('advancement-pending-spell-prepared_spell_refs')!
      .querySelector('[data-testid="option-spell:mage_armor"]') as HTMLButtonElement
    spellOption.click()
    await flushPromises()
    expect(button.disabled).toBe(false)
    button.click()
    await flushPromises()
    expect(rulesetGameplayApi.completeCardChoices).toHaveBeenCalledWith(
      'card-1',
      {
        advancements: [{ level: 4, feat_ref: 'feat:asi', ability_score_increases: { str: 2 } }],
        spellcasting: { prepared_spell_refs: ['spell:light', 'spell:mage_armor'] },
      },
      4,
      expect.any(String),
    )
    expect(wrapper.emitted('applied')?.[0]).toEqual([repaired])
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('shows the spell repair form when only a spell count is pending', async () => {
    vi.mocked(rulesetGameplayApi.fetchCardPendingChoices).mockResolvedValue({
      ok: true,
      revision: 2,
      missing: [{
        id: 'cantrip_count',
        kind: 'spell_selection',
        level: 4,
        expected: 2,
        actual: 1,
        list_key: 'cantrip_refs',
        selected_refs: ['spell:light'],
        options: [
          { value: 'spell:light', name: 'Light', level: 0 },
          { value: 'spell:mage_hand', name: 'Mage Hand', level: 0 },
        ],
        reason: 'level 4 expects two cantrips',
      }],
    })
    const repaired = { ruleset_character: { build: { level: 4 } }, ruleset_revision: 3 }
    vi.mocked(rulesetGameplayApi.completeCardChoices).mockResolvedValue({ ok: true, revision: 3, character: repaired })
    const h = makeApi(5)
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative(),
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(query('advancement-workbench-session')).toBeNull()
    expect(query('advancement-pending-repair')).not.toBeNull()
    expect(query('advancement-pending-info')).toBeNull()
    const button = query('advancement-complete-pending') as HTMLButtonElement
    expect(button.disabled).toBe(true)
    const option = query('advancement-pending-spell-cantrip_refs')!
      .querySelector('[data-testid="option-spell:mage_hand"]') as HTMLButtonElement
    option.click()
    await flushPromises()
    expect(button.disabled).toBe(false)
    button.click()
    await flushPromises()
    expect(rulesetGameplayApi.completeCardChoices).toHaveBeenCalledWith(
      'card-1',
      { spellcasting: { cantrip_refs: ['spell:light', 'spell:mage_hand'] } },
      2,
      expect.any(String),
    )
    wrapper.unmount()
  })

  it('fills an auto ability increase and submits it with the selected feat', async () => {
    vi.mocked(rulesetGameplayApi.fetchCardPendingChoices).mockResolvedValue({
      ok: true,
      revision: 2,
      missing: [pendingAdvancementRow(), pendingAbilityRow()],
    })
    const repaired = { ruleset_character: { build: { level: 4 } }, ruleset_revision: 3 }
    vi.mocked(rulesetGameplayApi.completeCardChoices).mockResolvedValue({ ok: true, revision: 3, character: repaired })
    const h = makeApi(5)
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 4 } }),
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    const block = query('advancement-pending-advancement')!
    const featSelect = block.querySelector('select') as HTMLSelectElement
    featSelect.value = 'feat:resilient'
    featSelect.dispatchEvent(new Event('change'))
    await flushPromises()
    expect(block.querySelector('[data-testid="advancement-pending-asi"]')).toBeNull()
    expect(block.querySelector('[data-testid="advancement-pending-asi-auto"]')?.textContent).toContain(
      useAppLocale().t('workbenchAdvancement.asiAuto', { ability: useAppLocale().t('attrConstitution'), points: 1 }),
    )
    const button = query('advancement-complete-pending') as HTMLButtonElement
    expect(button.disabled).toBe(false)
    button.click()
    await flushPromises()
    expect(rulesetGameplayApi.completeCardChoices).toHaveBeenCalledWith(
      'card-1',
      { advancements: [{ level: 4, feat_ref: 'feat:resilient', ability_score_increases: { con: 1 } }] },
      2,
      expect.any(String),
    )
    wrapper.unmount()
  })
})
