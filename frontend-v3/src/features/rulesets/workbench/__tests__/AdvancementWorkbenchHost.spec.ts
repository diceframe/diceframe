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

describe('AdvancementWorkbenchHost', () => {
  beforeEach(() => {
    resetPlanIds()
    useAppLocale().locale.value = 'zh-CN'
    vi.spyOn(rulesetGameplayApi, 'fetchCardPendingChoices').mockResolvedValue({ ok: true, revision: 1, missing: [] })
    vi.spyOn(rulesetGameplayApi, 'completeCardChoices').mockResolvedValue({ ok: true, revision: 1 })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('does not open a session while closed and loads once opened', async () => {
    const h = makeApi()
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: hostProps(h.api, { open: false }),
      attachTo: document.body,
    })
    await flushPromises()
    expect(h.planCalls).toHaveLength(0)
    expect(query('advancement-workbench-session')).toBeNull()

    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(h.planCalls).toHaveLength(1)
    expect(h.planCalls[0]).toMatchObject({ mode: 'advancement', target: SEAT_TARGET, target_level: 5 })
    expect(h.evalCalls[0]).toMatchObject({ target: SEAT_TARGET })
    expect(query('advancement-workbench-session')).not.toBeNull()
    wrapper.unmount()
  })

  it('does not fetch pending choices for a card while closed', async () => {
    const h = makeApi()
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: hostProps(h.api, { open: false, cardId: 'card-1' }),
      attachTo: document.body,
    })
    await flushPromises()
    expect(rulesetGameplayApi.fetchCardPendingChoices).not.toHaveBeenCalled()
    expect(h.planCalls).toHaveLength(0)
    wrapper.unmount()
  })

  it('resolves the rule and level from the canonical character for a seat target', async () => {
    const h = makeApi()
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: hostProps(h.api, { ruleId: '' }),
      attachTo: document.body,
    })
    await flushPromises()
    expect(h.planCalls).toHaveLength(1)
    expect(h.planCalls[0]).toMatchObject({
      mode: 'advancement',
      target: { kind: 'seat', game_key: 'g1', user_id: 'u1' },
      target_level: 5,
    })
    wrapper.unmount()
  })

  it('prefers a card target, derives level from build.level and passes the explicit rule id', async () => {
    const h = makeApi(3)
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 2 } }),
        cardId: 'card-1',
        ruleId: 'card_rule',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(h.planCalls).toHaveLength(1)
    expect(h.planCalls[0]).toMatchObject({
      mode: 'advancement',
      target: { kind: 'card', card_id: 'card-1' },
      target_level: 3,
    })
    expect(rulesetGameplayApi.fetchCardPendingChoices).toHaveBeenCalledWith('card-1')
    wrapper.unmount()
  })

  it('emits applied and closes after a successful commit', async () => {
    const h = makeApi()
    const character = { ruleset_character: { build: { level: 5 } }, level: 5 }
    h.api.commit = vi.fn(async (req) => makeCommitResult(req, { mode: 'advancement', character }))
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: hostProps(h.api),
      attachTo: document.body,
    })
    await flushPromises()
    ;(query('advancement-commit') as HTMLButtonElement).click()
    await flushPromises()
    expect(wrapper.emitted('applied')?.[0]).toEqual([character])
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('shows the unavailable notice and never plans for a non-authoritative character', async () => {
    const { t } = useAppLocale()
    const h = makeApi()
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: { level: 4, class: 'Fighter' },
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(h.planCalls).toHaveLength(0)
    expect(query('advancement-workbench-session')).toBeNull()
    expect(query('advancement-host-unavailable')?.textContent?.trim()).toBe(
      t('workbenchAdvancement.hostUnavailable'),
    )
    wrapper.unmount()
  })

  it('completes a pending subclass choice for a card target', async () => {
    vi.mocked(rulesetGameplayApi.fetchCardPendingChoices).mockResolvedValue({
      ok: true,
      revision: 4,
      missing: [{
        id: 'subclass_ref',
        options: [{ value: 'subclass:champion', name: 'Champion' }],
      }],
    })
    const repaired = { ruleset_character: { build: { level: 2 } }, ruleset_revision: 5 }
    vi.mocked(rulesetGameplayApi.completeCardChoices).mockResolvedValue({
      ok: true,
      revision: 5,
      character: repaired,
    })
    const h = makeApi(3)
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 2 } }),
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    const repair = query('advancement-pending-repair')
    expect(repair).not.toBeNull()
    expect(query('advancement-workbench-session')).toBeNull()
    const select = repair!.querySelector('select') as HTMLSelectElement
    select.value = 'subclass:champion'
    select.dispatchEvent(new Event('change'))
    await flushPromises()
    const button = query('advancement-complete-pending') as HTMLButtonElement
    expect(button.disabled).toBe(false)
    button.click()
    await flushPromises()
    expect(rulesetGameplayApi.completeCardChoices).toHaveBeenCalledWith(
      'card-1',
      { subclass_ref: 'subclass:champion' },
      4,
      expect.any(String),
    )
    expect(wrapper.emitted('applied')?.[0]).toEqual([repaired])
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('shows a repair error and stays open when completing the pending choice fails', async () => {
    vi.mocked(rulesetGameplayApi.fetchCardPendingChoices).mockResolvedValue({
      ok: true,
      revision: 4,
      missing: [{
        id: 'subclass_ref',
        options: [{ value: 'subclass:champion', name: 'Champion' }],
      }],
    })
    vi.mocked(rulesetGameplayApi.completeCardChoices).mockRejectedValue(new Error('repair failed'))
    const h = makeApi(3)
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 2 } }),
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    const select = query('advancement-pending-repair')!.querySelector('select') as HTMLSelectElement
    select.value = 'subclass:champion'
    select.dispatchEvent(new Event('change'))
    await flushPromises()
    ;(query('advancement-complete-pending') as HTMLButtonElement).click()
    await flushPromises()
    expect(query('advancement-pending-error')?.textContent).toContain('repair failed')
    expect(wrapper.emitted('applied')).toBeUndefined()
    wrapper.unmount()
  })

  it('hides the repair block when there is no pending subclass row', async () => {
    const h = makeApi()
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 2 } }),
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(query('advancement-pending-repair')).toBeNull()
    wrapper.unmount()
  })

  it('offers pending repair at max level without an advancement session', async () => {
    vi.mocked(rulesetGameplayApi.fetchCardPendingChoices).mockResolvedValue({
      ok: true,
      revision: 4,
      missing: [{
        id: 'subclass_ref',
        options: [{ value: 'subclass:champion', name: 'Champion' }],
      }],
    })
    const repaired = {
      ruleset_character: { build: { level: 20 } },
      ruleset_revision: 5,
    }
    vi.mocked(rulesetGameplayApi.completeCardChoices).mockResolvedValue({
      ok: true,
      revision: 5,
      character: repaired,
    })
    const h = makeApi()
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 20 } }),
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
        targetLevel: 20,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(h.planCalls).toHaveLength(0)
    expect(query('advancement-workbench-session')).toBeNull()
    const repair = query('advancement-pending-repair')
    expect(repair).not.toBeNull()
    const select = repair!.querySelector('select') as HTMLSelectElement
    select.value = 'subclass:champion'
    select.dispatchEvent(new Event('change'))
    await flushPromises()
    ;(query('advancement-complete-pending') as HTMLButtonElement).click()
    await flushPromises()
    expect(rulesetGameplayApi.completeCardChoices).toHaveBeenCalledWith(
      'card-1',
      { subclass_ref: 'subclass:champion' },
      4,
      expect.any(String),
    )
    expect(wrapper.emitted('applied')?.[0]).toEqual([repaired])
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('continues chaining to the goal after repairing pending choices', async () => {
    vi.mocked(rulesetGameplayApi.fetchCardPendingChoices)
      .mockResolvedValueOnce({
        ok: true,
        revision: 4,
        missing: [{
          id: 'subclass_ref',
          options: [{ value: 'subclass:champion', name: 'Champion' }],
        }],
      })
      .mockResolvedValue({ ok: true, revision: 5, missing: [] })
    const repaired = {
      ruleset_character: {
        locale: 'zh-CN',
        build: { level: 4 },
        rule_binding: { rule_id: 'dnd2024_srd' },
      },
      level: 4,
      ruleset_revision: 5,
    }
    vi.mocked(rulesetGameplayApi.completeCardChoices).mockResolvedValue({
      ok: true,
      revision: 5,
      character: repaired,
    })
    const h = makeApi(5)
    let commits = 0
    h.api.commit = vi.fn(async req => {
      commits += 1
      const level = 4 + commits
      return makeCommitResult(req, {
        mode: 'advancement',
        character: {
          ruleset_character: {
            locale: 'zh-CN',
            build: { level },
            rule_binding: { rule_id: 'dnd2024_srd' },
          },
          level,
        },
      })
    })
    const wrapper = mount(AdvancementWorkbenchHost, {
      props: {
        open: true,
        character: authoritative({ build: { level: 4 } }),
        cardId: 'card-1',
        ruleId: 'dnd2024_srd',
        api: h.api,
        targetLevel: 6,
      },
      attachTo: document.body,
    })
    await flushPromises()
    const select = query('advancement-pending-repair')!.querySelector('select') as HTMLSelectElement
    select.value = 'subclass:champion'
    select.dispatchEvent(new Event('change'))
    await flushPromises()
    ;(query('advancement-complete-pending') as HTMLButtonElement).click()
    await flushPromises()
    await nextTick()

    expect(wrapper.emitted('applied')).toBeUndefined()
    expect(wrapper.emitted('update:open')).toBeUndefined()
    expect(query('advancement-workbench-session')).not.toBeNull()
    expect(h.planCalls[0]).toMatchObject({ target_level: 5 })

    ;(query('advancement-commit') as HTMLButtonElement).click()
    await flushPromises()
    await nextTick()
    expect(wrapper.emitted('applied')).toBeUndefined()

    ;(query('advancement-commit') as HTMLButtonElement).click()
    await flushPromises()
    await nextTick()
    expect(wrapper.emitted('applied')).toHaveLength(1)
    expect((wrapper.emitted('applied')![0]![0] as JsonRecord).level).toBe(6)
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })
})
