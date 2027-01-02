import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  create: vi.fn(),
  push: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: mocks.push }),
}))

vi.mock('@/api/endpoints', () => ({
  catalogApi: { worlds: vi.fn(), rules: vi.fn() },
  gamesApi: { create: mocks.create },
}))

vi.mock('@/lib/theme', () => ({
  useThemeState: () => ({ resolveCoverUrl: () => '' }),
}))

import { i18n, useAppLocale } from '@/lib/i18n'
import QuickStarterCards from '../QuickStarterCards.vue'
import {
  applyLaunchPresetIntent,
  resolveLaunchPresetAgainstCatalog,
  validateLaunchPresetIntent,
} from '../launchPresets'
import { ref } from 'vue'
import type { AdventureSummary } from '../adventureSelection'
import type { RuleSummary, WorldSummary } from '@/api/types'

const SAMPLE_WORLDS: WorldSummary[] = [
  { world_id: 'default_fantasy', name: 'Fantasy Realm' },
  { world_id: 'default_fantasy_en', name: 'Fantasy Realm EN' },
]

const SAMPLE_RULES: RuleSummary[] = [
  { rule_id: 'freeform_fantasy', name: 'Freeform Fantasy' },
  { rule_id: 'dnd2024', name: 'D&D 2024' },
]

const MULTI_ADVENTURES: AdventureSummary[] = [
  { adventure_id: 'adv_alpha', name: 'Alpha', source_kind: 'plugin', source_id: 'pack-multi' },
  { adventure_id: 'adv_beta', name: 'Beta', source_kind: 'plugin', source_id: 'pack-multi' },
  { adventure_id: 'adv_dup', name: 'Dup 1', source_kind: 'builtin', source_id: '' },
  { adventure_id: 'adv_dup', name: 'Dup 2', source_kind: 'user', source_id: '' },
]

describe('E03 launchPresets (intent-only)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    useAppLocale().locale.value = 'en'
    mocks.create.mockReset()
    mocks.push.mockReset()
  })

  it('rejects presets carrying auth flags, handles, paths, runtime objects, snapshots, or executable code', () => {
    const forbiddenPayloads: Array<Record<string, unknown>> = [
      { id: 'p1', rule_id: 'dnd2024', explicit_create_enabled: true },
      { id: 'p2', rule_id: 'dnd2024', confirmedRevision: 'sha256:fake' },
      { id: 'p3', rule_id: 'dnd2024', builderContextId: 'bctx_evil' },
      { id: 'p4', rule_id: 'dnd2024', context_id: 'bctx_evil' },
      { id: 'p5', rule_id: 'dnd2024', file_path: '/etc/passwd' },
      { id: 'p6', rule_id: 'dnd2024', world_id: '../secret-world' },
      { id: 'p7', rule_id: 'dnd2024', adventure_source_id: 'C:\\evil\\pack' },
      { id: 'p8', rule_id: 'dnd2024', requested_modules: ['file:///tmp/evil'] },
      { id: 'p9', rule_id: 'dnd2024', runtime: { id: 'core:dnd2024' } },
      { id: 'p10', rule_id: 'dnd2024', snapshot: { hp: 999 } },
      { id: 'p11', rule_id: 'dnd2024', code: 'alert(1)' },
      { id: 'p12', rule_id: 'dnd2024', onApply: () => 'boom' },
    ]
    for (const raw of forbiddenPayloads) {
      const result = validateLaunchPresetIntent(raw)
      expect(result.ok, `should reject ${JSON.stringify(raw)}`).toBe(false)
    }

    const valid = validateLaunchPresetIntent({
      id: 'safe-preset',
      launch_mode: 'adventure',
      rule_id: 'dnd2024',
      world_id: 'default_fantasy_en',
      adventure_id: 'adv_beta',
      adventure_source_kind: 'plugin',
      adventure_source_id: 'pack-multi',
      requested_modules: ['pack-extra', 'pack-extra'],
      default_hero_name: 'Aria',
      difficulty: 'standard',
      narrative_perspective: 'immersive',
      story_mode: 'dialogue',
      lorebook_policy: 'world_default',
    })
    expect(valid.ok).toBe(true)
    if (valid.ok) {
      expect(valid.intent.requested_modules).toEqual(['pack-extra'])
      expect(valid.intent.adventure_id).toBe('adv_beta')
    }
  })

  it('matches exact (adventure_id, source_kind, source_id) within a multi-adventure package', () => {
    const validated = validateLaunchPresetIntent({
      id: 'multi-beta',
      launch_mode: 'adventure',
      rule_id: 'dnd2024',
      world_id: 'default_fantasy_en',
      adventure_id: 'adv_beta',
      adventure_source_kind: 'plugin',
      adventure_source_id: 'pack-multi',
    })
    expect(validated.ok).toBe(true)
    if (!validated.ok) return

    const resolved = resolveLaunchPresetAgainstCatalog(validated.intent, {
      worlds: SAMPLE_WORLDS,
      rules: SAMPLE_RULES,
      adventures: MULTI_ADVENTURES,
      installedModuleIds: ['pack-multi'],
    })
    expect(resolved.ok).toBe(true)
    if (resolved.ok) {
      expect(resolved.adventure?.adventure_id).toBe('adv_beta')
      expect(resolved.adventure?.source_id).toBe('pack-multi')
    }
  })

  it('fails closed on stale presets and missing sources (world, rule, adventure, module)', () => {
    const base = { id: 'stale', rule_id: 'missing_rule', world_id: 'missing_world', requested_modules: ['gone-mod'] }
    const validated = validateLaunchPresetIntent(base)
    expect(validated.ok).toBe(true)
    if (!validated.ok) return

    const resolved = resolveLaunchPresetAgainstCatalog(validated.intent, {
      worlds: SAMPLE_WORLDS,
      rules: SAMPLE_RULES,
      adventures: MULTI_ADVENTURES,
      installedModuleIds: ['pack-multi'],
    })
    expect(resolved.ok).toBe(false)
    if (!resolved.ok) {
      expect(resolved.issues).toEqual(expect.arrayContaining(['missing_rule', 'missing_world', 'missing_module']))
    }

    const missingAdv = validateLaunchPresetIntent({
      id: 'missing-adv',
      launch_mode: 'adventure',
      rule_id: 'dnd2024',
      adventure_id: 'uninstalled_adv',
      adventure_source_kind: 'plugin',
      adventure_source_id: 'pack-gone',
    })
    expect(missingAdv.ok).toBe(true)
    if (!missingAdv.ok) return
    const resAdv = resolveLaunchPresetAgainstCatalog(missingAdv.intent, {
      worlds: SAMPLE_WORLDS,
      rules: SAMPLE_RULES,
      adventures: MULTI_ADVENTURES,
      installedModuleIds: ['pack-multi'],
    })
    expect(resAdv.ok).toBe(false)
    if (!resAdv.ok) {
      expect(resAdv.issues).toContain('missing_adventure')
    }
  })

  it('protects existing Step 2 character drafts and invalidates prior preview confirmation when switching presets', () => {
    const launchMode = ref<'template' | 'custom' | 'adventure' | 'seed'>('template')
    const selectedRuleId = ref('freeform_fantasy')
    const selectedWorldId = ref('default_fantasy')
    const templateWorldName = ref('Old')
    const templateWorldDesc = ref('')
    const lorebookPolicy = ref<'world_default' | 'custom' | 'blank'>('blank')
    const difficulty = ref<'easy' | 'standard' | 'hard'>('hard')
    const narrativePerspective = ref<'auto' | 'immersive' | 'third_person'>('auto')
    const storyMode = ref<'prose' | 'dialogue'>('prose')
    const party = ref([
      { id: 'seat-1', character_name: 'MyCustomHero', race: 'Elf', class: 'Wizard', background: 'Sage', control: 'human' as const },
    ])
    const invalidate = vi.fn()
    const runPreview = vi.fn()

    const intentResult = validateLaunchPresetIntent({
      id: 'switch-preset',
      launch_mode: 'template',
      rule_id: 'dnd2024',
      world_id: 'default_fantasy_en',
      default_hero_name: 'StarterHero',
      difficulty: 'standard',
      narrative_perspective: 'immersive',
      story_mode: 'dialogue',
      lorebook_policy: 'world_default',
    })
    expect(intentResult.ok).toBe(true)
    if (!intentResult.ok) return

    applyLaunchPresetIntent(intentResult.intent, {
      worldName: 'Fantasy Realm EN',
      worldDesc: '',
      launchMode,
      selectedRuleId,
      selectedWorldId,
      templateWorldName,
      templateWorldDesc,
      lorebookPolicy,
      difficulty,
      narrativePerspective,
      storyMode,
      party,
      onIntentApplied: () => {
        invalidate()
        runPreview()
      },
    })

    // Intent fields updated
    expect(selectedRuleId.value).toBe('dnd2024')
    expect(selectedWorldId.value).toBe('default_fantasy_en')
    expect(difficulty.value).toBe('standard')
    // Existing character draft preserved untouched
    expect(party.value[0].character_name).toBe('MyCustomHero')
    expect(party.value[0].class).toBe('Wizard')
    // Must re-run preview & invalidate old confirmation
    expect(invalidate).toHaveBeenCalledTimes(1)
    expect(runPreview).toHaveBeenCalledTimes(1)

    // When seat #1 is completely empty, starter hero name may fill as initial intent
    party.value = [{ id: 'seat-1', character_name: '', race: '', class: '', background: '', control: 'human' as const }]
    applyLaunchPresetIntent(intentResult.intent, {
      worldName: 'Fantasy Realm EN',
      worldDesc: '',
      launchMode,
      selectedRuleId,
      selectedWorldId,
      templateWorldName,
      templateWorldDesc,
      lorebookPolicy,
      difficulty,
      narrativePerspective,
      storyMode,
      party,
      onIntentApplied: () => {
        invalidate()
        runPreview()
      },
    })
    expect(party.value[0].character_name).toBe('StarterHero')
  })

  it('emits apply-intent instead of calling gamesApi.create when QuickStarterCards is intentOnly', async () => {
    const wrapper = mount(QuickStarterCards, {
      props: {
        worlds: SAMPLE_WORLDS,
        rules: SAMPLE_RULES,
        intentOnly: true,
      },
      global: { plugins: [i18n, createPinia()] },
    })

    const cards = wrapper.findAll('section button')
    expect(cards.length).toBeGreaterThan(0)
    await cards[0].trigger('click')
    await flushPromises()

    const applyBtn = wrapper.find('[data-testid="quick-starter-apply-btn"]')
    expect(applyBtn.exists()).toBe(true)
    await applyBtn.trigger('click')
    await flushPromises()

    expect(mocks.create).not.toHaveBeenCalled()
    const emitted = wrapper.emitted('apply-intent')
    expect(emitted).toHaveLength(1)
    const intent = emitted![0][0] as unknown as Record<string, unknown>
    expect(intent.rule_id).toBe('freeform_fantasy')
    expect(intent.world_id).toBe('default_fantasy_en')
    expect(intent).not.toHaveProperty('explicit_create_enabled')
    expect(intent).not.toHaveProperty('confirmedRevision')
    expect(intent).not.toHaveProperty('builderContextId')
    wrapper.unmount()
  })

  it('keeps legacy QuickStarterCards launch (intentOnly=false) free of explicit negotiation fields', async () => {
    mocks.create.mockResolvedValueOnce({ ok: true, game_key: 'gk-legacy' })
    const wrapper = mount(QuickStarterCards, {
      props: {
        worlds: SAMPLE_WORLDS,
        rules: SAMPLE_RULES,
      },
      global: { plugins: [i18n, createPinia()] },
    })

    await wrapper.findAll('section button')[0].trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="quick-starter-launch-btn"]').trigger('click')
    await flushPromises()

    expect(mocks.create).toHaveBeenCalledTimes(1)
    const sent = mocks.create.mock.calls[0][0] as Record<string, unknown>
    expect(sent.rule_id).toBe('freeform_fantasy')
    expect(sent).not.toHaveProperty('module_selection')
    expect(sent).not.toHaveProperty('selection_revision')
    expect(sent).not.toHaveProperty('creation_request_id')
    wrapper.unmount()
  })
})
