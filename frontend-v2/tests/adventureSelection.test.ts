import { effectScope, nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import {
  adventureKey,
  parseAdventureKey,
  resolveLaunchTarget,
  useAdventureSelection,
  type AdventureLaunchTarget,
} from '../src/features/create/adventureSelection'
import type { AdventureSummary, RuleSummary, WorldTemplateSummary } from '../src/api/types'

const FORMAT = 'diceframe:adventure-graph-v2'
const RUNTIME = { id: 'core:dnd2024', minimum_version: 1 }

const builtin: AdventureSummary = {
  adventure_id: 'shared:quest', source_kind: 'builtin', source_id: '', name: 'Builtin', summary: '',
  version: '1', format: FORMAT, world_policy: 'portable', recommended_world_id: '',
  required_runtime: RUNTIME, estimated_minutes: 0, compatibility: 'compatible', incompatibility_reasons: [],
}
const user: AdventureSummary = { ...builtin, source_kind: 'user', name: 'Mine' }
const castle: AdventureSummary = {
  ...builtin, source_kind: 'plugin', source_id: 'castle', name: 'Castle',
  world_policy: 'fixed', recommended_world_id: 'castle_world',
}
const tower: AdventureSummary = { ...castle, source_id: 'tower', name: 'Tower', recommended_world_id: 'tower_world' }

const rules = [
  { rule_id: 'legacy' },
  { rule_id: 'dnd', ruleset_runtime: { id: 'core:dnd2024', version: 1, capabilities: { adventure_formats: [FORMAT] } } },
] as unknown as RuleSummary[]
const worlds = (ids: string[]) => ids.map(id => ({ id } as unknown as WorldTemplateSummary))

/** The composable expects the real api signature; vitest mocks are looser. */
type RequestFn = NonNullable<Parameters<typeof useAdventureSelection>[0]['request']>
const request = (mock: ReturnType<typeof vi.fn>) => mock as unknown as RequestFn

function setup(adventures: AdventureSummary[] = [builtin, user, castle, tower], installedWorlds = worlds(['forest', 'castle_world', 'tower_world'])) {
  const api = vi.fn().mockResolvedValue({ ok: true, adventures })
  const scope = effectScope()
  const rule = ref('legacy'), world = ref('forest'), language = ref('zh-CN'), mode = ref('template'), supported = ref(true)
  const worldList = ref<WorldTemplateSummary[]>(installedWorlds)
  const selection = scope.run(() => useAdventureSelection({ rule, world, worlds: worldList, language, mode, supported, request: api }))!
  return { scope, selection, rule, world, language, supported, api, worldList, adventures }
}

const launch = (selection: ReturnType<typeof setup>['selection'], target: AdventureLaunchTarget) =>
  selection.initializeLaunch(target, rules)

describe('adventure launch selection', () => {
  it('requests an adventure choice before checking an unselected package for compatibility', async () => {
    const state = setup()
    await flushPromises()
    state.supported.value = false
    state.selection.selectPlayMode('adventure')
    expect(state.selection.issue.value).toBe('adventureSelectionRequired')
    expect(state.selection.ready.value).toBe(false)
    expect(state.selection.bindingPayload.value.adventure_id).toBe('')
    state.scope.stop()
  })

  it('does not restore an old discovery catalogue after the content language changes', async () => {
    let oldResult!: (value: unknown) => void
    let newResult!: (value: unknown) => void
    const oldRequest = new Promise(resolve => { oldResult = resolve })
    const newRequest = new Promise(resolve => { newResult = resolve })
    const api = vi.fn((url: string) => url.endsWith('language=ja') ? newRequest : oldRequest)
    const scope = effectScope()
    const rule = ref('legacy'), world = ref('forest'), language = ref('zh-CN'), mode = ref('template'), supported = ref(true)
    const selection = scope.run(() => useAdventureSelection({
      rule, world, worlds: ref(worlds(['forest'])), language, mode, supported, request: request(api),
    }))!
    language.value = 'ja'
    await nextTick()
    newResult({ ok: true, adventures: [{ ...builtin, name: 'Japanese discovery' }] })
    await flushPromises()
    oldResult({ ok: true, adventures: [{ ...builtin, name: 'Old discovery' }] })
    await flushPromises()
    expect(selection.availableModuleAdventures.value[0]?.name).toBe('Japanese discovery')
    scope.stop()
  })

  it('does not apply a pending adventure handoff after the user switches to free play', async () => {
    const state = setup()
    await flushPromises()
    let resolve!: (value: unknown) => void
    state.api.mockReturnValue(new Promise(done => { resolve = done }))
    const pending = launch(state.selection, { module_id: 'castle', adventure_id: castle.adventure_id })
    state.selection.selectPlayMode('free')
    resolve({ ok: true, adventures: [castle] })
    await pending
    expect(state.selection.playMode.value).toBe('free')
    expect(state.selection.selectedKey.value).toBe('')
    expect(state.world.value).toBe('forest')
    expect(state.rule.value).toBe('legacy')
    state.scope.stop()
  })

  it('uses selected rule/world compatibility rather than global discovery metadata', async () => {
    const api = vi.fn((url: string) => Promise.resolve({ ok: true, adventures: [
      url.includes('rule_id=') ? castle : { ...castle, compatibility: 'incompatible', incompatibility_reasons: ['ruleset_runtime_unavailable', 'world_mismatch'] },
    ] }))
    const scope = effectScope()
    const rule = ref('legacy'), world = ref('forest'), language = ref('zh-CN'), mode = ref('template'), supported = ref(true)
    const selection = scope.run(() => useAdventureSelection({
      rule, world, worlds: ref(worlds(['forest', 'castle_world'])), language, mode, supported, request: request(api),
    }))!
    await launch(selection, { module_id: 'castle', adventure_id: castle.adventure_id })
    await flushPromises()
    expect(selection.ready.value).toBe(true)
    expect(selection.selectedAdventure.value?.compatibility).toBe('compatible')
    expect(api.mock.calls.some(([url]) => String(url).includes('rule_id=dnd&world_id=castle_world'))).toBe(true)
    scope.stop()
  })

  it('discovers the global catalogue before a rule or world is selected', async () => {
    const api = vi.fn().mockResolvedValue({ ok: true, adventures: [builtin] })
    const scope = effectScope()
    const rule = ref(''), world = ref(''), language = ref('zh-CN'), mode = ref('template'), supported = ref(true)
    const selection = scope.run(() => useAdventureSelection({
      rule, world, worlds: ref([]), language, mode, supported, request: api,
    }))!
    await flushPromises()
    expect(api.mock.calls.some(([url]) => String(url) === '/adventures?language=zh-CN')).toBe(true)
    expect(selection.availableModuleAdventures.value).toHaveLength(1)
    scope.stop()
  })

  it('preselects the exact module source, a compatible runtime and its fixed world', async () => {
    const state = setup()
    await flushPromises()
    await launch(state.selection, { module_id: 'castle', adventure_id: castle.adventure_id })
    await flushPromises()
    expect(state.rule.value).toBe('dnd')
    expect(state.world.value).toBe('castle_world')
    expect(state.selection.playMode.value).toBe('adventure')
    expect(state.selection.selectedAdventure.value?.name).toBe('Castle')
    expect(state.selection.bindingPayload.value).toEqual({ adventure_id: 'shared:quest', adventure_source_kind: 'plugin', adventure_source_id: 'castle' })
    expect(state.api.mock.calls.some(([url]) => String(url).includes('rule_id=dnd') && String(url).includes('world_id=castle_world'))).toBe(true)
    state.scope.stop()
  })

  it('keeps an unavailable launch blocked instead of silently creating free play', async () => {
    const state = setup()
    await launch(state.selection, { module_id: 'missing', adventure_id: 'shared:quest' })
    expect(state.selection.playMode.value).toBe('adventure')
    expect(state.selection.issue.value).toBe('adventureLaunchUnavailable')
    expect(state.selection.ready.value).toBe(false)
    expect(state.selection.bindingPayload.value.adventure_id).toBe('')
    state.selection.selectPlayMode('free')
    expect(state.selection.issue.value).toBe('')
    state.scope.stop()
  })

  it('preserves an incompatible selection after world changes and requires review', async () => {
    const state = setup([castle])
    await launch(state.selection, { module_id: 'castle', adventure_id: castle.adventure_id })
    await flushPromises()
    state.api.mockResolvedValue({ ok: true, adventures: [{ ...castle, compatibility: 'incompatible', incompatibility_reasons: ['world_mismatch'] }] })
    state.world.value = 'forest'
    await flushPromises()
    expect(state.selection.selectedAdventure.value?.adventure_id).toBe('shared:quest')
    expect(state.selection.ready.value).toBe(false)
    expect(state.selection.issue.value).toBe('adventureLaunchIncompatible')
    state.scope.stop()
  })

  // --- exact source identity (review N08) -----------------------------------

  it('keeps the exact source identity from the selector instead of guessing it from the id', async () => {
    const state = setup()
    await flushPromises()
    await state.selection.selectAdventure(adventureKey(user), rules)
    await flushPromises()
    expect(state.selection.selectedAdventure.value?.name).toBe('Mine')
    expect(state.selection.bindingPayload.value).toEqual({ adventure_id: 'shared:quest', adventure_source_kind: 'user', adventure_source_id: '' })
    // A builtin package with the same id is still reachable and stays distinct.
    await state.selection.selectAdventure(adventureKey(builtin), rules)
    await flushPromises()
    expect(state.selection.selectedAdventure.value?.name).toBe('Builtin')
    expect(state.selection.bindingPayload.value.adventure_source_kind).toBe('builtin')
    state.scope.stop()
  })

  it('resolves the legacy module deep link only inside its own module', async () => {
    const state = setup()
    await flushPromises()
    await launch(state.selection, { module_id: 'tower', adventure_id: castle.adventure_id })
    await flushPromises()
    expect(state.selection.selectedAdventure.value?.name).toBe('Tower')
    expect(state.selection.bindingPayload.value.adventure_source_id).toBe('tower')
    // Switching sources through the selector moves module context with the item.
    await state.selection.selectAdventure(adventureKey(castle), rules)
    await flushPromises()
    expect(state.selection.moduleId.value).toBe('castle')
    expect(state.selection.bindingPayload.value.adventure_source_id).toBe('castle')
    expect(state.selection.bindingPayload.value).toEqual({ adventure_id: 'shared:quest', adventure_source_kind: 'plugin', adventure_source_id: 'castle' })
    state.scope.stop()
  })

  it('keeps the legacy source-less deep link working when it is unique', async () => {
    const state = setup([{ ...builtin, name: 'Only builtin' }])
    await flushPromises()
    await launch(state.selection, { adventure_id: 'shared:quest' })
    await flushPromises()
    expect(state.selection.selectedAdventure.value?.name).toBe('Only builtin')
    expect(state.selection.bindingPayload.value).toEqual({ adventure_id: 'shared:quest', adventure_source_kind: 'builtin', adventure_source_id: '' })
    state.scope.stop()
  })

  it('fails closed when a source-less deep link is ambiguous instead of picking a source', async () => {
    const state = setup([builtin, user])
    await flushPromises()
    await launch(state.selection, { adventure_id: 'shared:quest' })
    await flushPromises()
    expect(state.selection.issue.value).toBe('adventureSourceAmbiguous')
    expect(state.selection.ready.value).toBe(false)
    expect(state.selection.selectedKey.value).toBe('')
    expect(state.selection.bindingPayload.value.adventure_id).toBe('')
    state.scope.stop()
  })

  it('never lets a source-less deep link select a plugin package', async () => {
    const state = setup([castle])
    await flushPromises()
    await launch(state.selection, { adventure_id: 'shared:quest' })
    await flushPromises()
    expect(state.selection.issue.value).toBe('adventureLaunchUnavailable')
    expect(state.selection.bindingPayload.value.adventure_id).toBe('')
    state.scope.stop()
  })

  it('drops a stale selection when the exact source is gone', async () => {
    const state = setup()
    await flushPromises()
    await state.selection.selectAdventure(adventureKey(castle), rules)
    await flushPromises()
    state.api.mockResolvedValue({ ok: true, adventures: [builtin, user, tower] })
    await state.selection.selectAdventure(adventureKey(castle), rules)
    await flushPromises()
    expect(state.selection.issue.value).toBe('adventureLaunchUnavailable')
    expect(state.selection.selectedKey.value).toBe('')
    expect(state.selection.bindingPayload.value.adventure_id).toBe('')
    state.scope.stop()
  })

  // --- world policy ---------------------------------------------------------

  it('blocks a fixed-world package whose world is missing but keeps it selected and explainable', async () => {
    const state = setup([castle], worlds(['forest']))
    await flushPromises()
    await launch(state.selection, { module_id: 'castle', adventure_id: castle.adventure_id })
    await flushPromises()
    expect(state.selection.selectedAdventure.value?.name).toBe('Castle')
    expect(state.selection.issue.value).toBe('adventureWorldMissing')
    expect(state.selection.ready.value).toBe(false)
    expect(state.world.value).toBe('forest')
    // Installing the world resolves the state without re-selecting the package.
    state.worldList.value = worlds(['forest', 'castle_world'])
    await flushPromises()
    expect(state.selection.issue.value).toBe('')
    state.scope.stop()
  })

  it('applies an installed recommended world once for a fixed package', async () => {
    const state = setup([castle], worlds(['forest', 'castle_world']))
    await flushPromises()
    await launch(state.selection, { module_id: 'castle', adventure_id: castle.adventure_id })
    await flushPromises()
    expect(state.world.value).toBe('castle_world')
    expect(state.selection.issue.value).toBe('')
    expect(state.selection.ready.value).toBe(true)
    state.scope.stop()
  })

  it('keeps a portable package launchable on other installed worlds when its recommended world is missing', async () => {
    const portable: AdventureSummary = { ...builtin, source_kind: 'plugin', source_id: 'fu', name: 'Press Start', world_policy: 'portable', recommended_world_id: 'press_start' }
    const state = setup([portable], worlds(['forest']))
    await flushPromises()
    await launch(state.selection, { module_id: 'fu', adventure_id: portable.adventure_id })
    await flushPromises()
    expect(state.selection.issue.value).toBe('')
    expect(state.selection.ready.value).toBe(true)
    // Portable mode may stay on an installed world; the world is not silently replaced.
    expect(state.world.value).toBe('forest')
    expect(state.selection.bindingPayload.value.adventure_source_id).toBe('fu')
    state.scope.stop()
  })

  // --- draft restore --------------------------------------------------------

  it('restores a draft selection with its exact source identity', async () => {
    const state = setup()
    await flushPromises()
    state.selection.selectPlayMode('adventure')
    // Drafts store the catalogue key; module context moves with it.
    state.selection.moduleId.value = ''
    state.selection.restoreSelection(adventureKey(tower))
    await flushPromises()
    expect(state.selection.moduleId.value).toBe('tower')
    expect(state.selection.selectedKey.value).toBe(adventureKey(tower))
    expect(state.selection.ready.value).toBe(true)
    expect(state.selection.bindingPayload.value).toEqual({ adventure_id: 'shared:quest', adventure_source_kind: 'plugin', adventure_source_id: 'tower' })
    state.scope.stop()
  })

  it('restores a user adventure draft without collapsing it into a builtin package', async () => {
    const state = setup()
    await flushPromises()
    state.selection.selectPlayMode('adventure')
    state.selection.restoreSelection(adventureKey(user))
    await flushPromises()
    expect(state.selection.selectedAdventure.value?.name).toBe('Mine')
    expect(state.selection.bindingPayload.value.adventure_source_kind).toBe('user')
    expect(state.selection.moduleId.value).toBe('')
    state.scope.stop()
  })

  it('ignores an unparseable draft key instead of selecting some adventure', async () => {
    const state = setup()
    await flushPromises()
    state.selection.selectPlayMode('adventure')
    state.selection.restoreSelection('not-a-key')
    await flushPromises()
    expect(state.selection.selectedKey.value).toBe('')
    expect(state.selection.issue.value).toBe('adventureSelectionRequired')
    state.scope.stop()
  })
})

describe('adventure launch identity helpers', () => {
  it('round-trips a catalogue key without losing the source', () => {
    expect(parseAdventureKey(adventureKey(tower))).toEqual({ source_kind: 'plugin', source_id: 'tower', adventure_id: 'shared:quest' })
    expect(parseAdventureKey(adventureKey(user))).toEqual({ source_kind: 'user', source_id: '', adventure_id: 'shared:quest' })
    expect(parseAdventureKey('[]')).toBeNull()
    expect(parseAdventureKey('')).toBeNull()
  })

  it('separates the same adventure id under different sources', () => {
    const list = [builtin, user, castle, tower]
    expect(resolveLaunchTarget(list, { adventure_id: 'shared:quest', source_kind: 'user', source_id: '' })).toEqual([user])
    expect(resolveLaunchTarget(list, { adventure_id: 'shared:quest', source_kind: 'builtin', source_id: '' })).toEqual([builtin])
    expect(resolveLaunchTarget(list, { adventure_id: 'shared:quest', module_id: 'tower' })).toEqual([tower])
    expect(resolveLaunchTarget(list, { adventure_id: 'shared:quest' })).toEqual([builtin, user])
    expect(resolveLaunchTarget(list, { adventure_id: 'shared:quest' })).toHaveLength(2)
  })
})