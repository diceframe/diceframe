import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { CharacterCard, RuleSummary } from '@/api/types'
import type { PartyDraft } from '@/pages/create/CreatePartyStep.vue'

const mocks = vi.hoisted(() => ({
  importCards: vi.fn(),
  rules: vi.fn(),
  worlds: vi.fn(),
  listCards: vi.fn(),
  books: vi.fn(),
  routeQuery: {} as Record<string, unknown>,
}))

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: mocks.routeQuery }),
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/api/endpoints', () => ({
  catalogApi: {
    rules: mocks.rules,
    worlds: mocks.worlds,
  },
  charactersApi: {
    importCards: mocks.importCards,
    listCards: mocks.listCards,
  },
  lorebookApi: {
    books: mocks.books,
  },
  generationApi: {
    generateWorld: vi.fn(),
    generateRule: vi.fn(),
  },
}))

vi.mock('@/features/portraits/StandingPortraitDrawer.vue', () => ({
  default: defineComponent({
    name: 'StandingPortraitDrawer',
    props: {
      open: { type: Boolean, default: false },
      characterName: { type: String, default: '' },
      initialPrompt: { type: String, default: '' },
      standingPortrait: { type: Object, default: null },
      voiceProfile: { type: String, default: '' },
    },
    emits: ['update:open', 'saveDraft', 'close'],
    setup(props, { emit }) {
      return () => props.open
        ? h('div', { 'data-testid': 'stub-portrait-drawer', 'data-name': props.characterName }, [
            h('button', {
              type: 'button',
              'data-testid': 'stub-save-draft-btn',
              onClick: () => {
                emit('saveDraft', {
                  standing_portrait: { kind: 'upload', asset_id: 'sp_heroine_1' },
                  standing_portrait_expressions: {
                    happy: { kind: 'upload', asset_id: 'sp_heroine_happy' },
                  },
                  voice_profile: 'edge:zh-CN-XiaoyiNeural',
                  live2d_model_url: '/models/lin/lin.model3.json',
                  live2d_controls: { disabledMotions: ['idle_2'] },
                })
                emit('update:open', false)
                emit('close')
              },
            }, 'save'),
          ])
        : null
    },
  }),
}))

import CreateGalCastStep from '../CreateGalCastStep.vue'
import { serializeInitialCast, type InitialCastDraft } from '../initialCast'
import { buildCreateGamePayload, type BuildCreatePayloadInput } from '@/features/create/createDraftStorage'
import { resolveQuickStarters } from '@/features/create/onboardingCatalog'
import { resolveCreateRuleFromQuery, useCreateCatalog } from '@/pages/create/useCreateCatalog'
import { useCreateWizardState } from '@/pages/create/useCreateWizardState'
import { i18n, useAppLocale } from '@/lib/i18n'

const GAL_RULE: RuleSummary = {
  rule_id: 'gal_narrative',
  name: 'GAL Narrative',
  dice_system: 'none',
  classes: [
    { id: 'transfer_student', name: 'Transfer Student', description: 'New face in town' },
    { id: 'club_member', name: 'Club Member', description: 'After-school club' },
  ],
} as unknown as RuleSummary

const SAMPLE_CARD: CharacterCard = {
  id: 'card-lin',
  card_id: 'card-lin',
  character_name: 'Lin Wanqing',
  class: 'Librarian',
  background: 'Keeps the old lighthouse library.',
  profile: { personality: 'Quiet and warm', appearance: 'Long dark hair' },
}

function makePayloadInput(overrides: Partial<BuildCreatePayloadInput> = {}): BuildCreatePayloadInput {
  return {
    launchMode: 'template',
    effectivePlayMode: 'gal',
    effectiveSolo: true,
    nameTrim: 'Horizon Strait',
    descTrim: '',
    selectedRuleId: 'gal_narrative',
    selectedWorldId: 'horizon_strait',
    generatedWorldId: '',
    lorebookPolicy: 'world_default',
    bookBindings: [],
    adventureBinding: { adventure_id: '', adventure_source_kind: '', adventure_source_id: '' },
    moduleWorldApplies: false,
    moduleWorldId: '',
    recommendedWorldInstalled: false,
    recommendedWorldId: '',
    gameLanguage: 'zh-CN',
    difficulty: 'standard',
    narrativePerspective: 'immersive',
    storyMode: 'dialogue',
    supportsAdvancement: false,
    advancementMode: 'milestone',
    advancementAuthority: 'ai_gm',
    gmStyleFollowWorld: true,
    gmTone: '',
    gmVerbosity: 'normal',
    gmPace: 'normal',
    gmCustomInstructions: '',
    openRoom: false,
    roomPassword: '',
    mapBackground: { kind: 'auto' },
    players: [{ character_name: 'Ren', control: 'human' }],
    ...overrides,
  }
}

describe('CreateGalCastStep & Wave 3B GAL creation flow', () => {
  beforeEach(() => {
    localStorage.clear()
    mocks.importCards.mockReset()
    mocks.rules.mockReset()
    mocks.worlds.mockReset()
    mocks.listCards.mockReset()
    mocks.books.mockReset()
    mocks.routeQuery = {}
    useAppLocale().locale.value = 'zh-CN'
  })

  it('edits protagonist fields without exposing HP/stats/multiplayer password', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const party: PartyDraft[] = [
      { id: 'seat-1', character_name: 'Ren', race: '', class: '', background: 'Summer visitor', control: 'human' },
    ]
    const wrapper = mount(CreateGalCastStep, {
      props: {
        party,
        cards: [SAMPLE_CARD],
        selectedRule: GAL_RULE,
        gameLanguage: 'zh-CN',
        importEmbeddedLore: true,
        initialCast: [],
      },
      global: { plugins: [i18n, pinia] },
    })

    expect(wrapper.find('[data-testid="gal-protagonist-name"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('HP ')
    expect(wrapper.find('input[type="password"]').exists()).toBe(false)

    await wrapper.get('[data-testid="gal-protagonist-name"]').setValue('Kaito')
    const updates = wrapper.emitted('update-seat')
    expect(updates?.[0]).toEqual([0, { character_name: 'Kaito' }])

    const presetBtn = wrapper.findAll('button').find(b => b.text() === 'Transfer Student')
    expect(presetBtn).toBeDefined()
    await presetBtn!.trigger('click')
    expect(wrapper.emitted('update-seat')?.[1]).toEqual([0, { class: 'Transfer Student' }])
    wrapper.unmount()
  })

  it('adds manual cast member, adds from library, and imports ST card as NPC without touching protagonist', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const cast = ref<InitialCastDraft[]>([])
    const party: PartyDraft[] = [
      { id: 'seat-1', character_name: 'Protagonist Ren', race: '', class: 'Transfer Student', background: '', control: 'human' },
    ]
    mocks.importCards.mockResolvedValueOnce({
      ok: true,
      card: {
        card_id: 'card-st-1',
        character_name: 'Sakura',
        background: 'From an imported ST card',
        profile: { personality: 'Cheerful' },
      },
    })

    const wrapper = mount(CreateGalCastStep, {
      props: {
        party,
        cards: [SAMPLE_CARD],
        selectedRule: GAL_RULE,
        selectedAdventure: {
          world_seed: { entities: [{ entity_id: 'lin_wanqing', kind: 'npc' }] },
        },
        gameLanguage: 'zh-CN',
        importEmbeddedLore: true,
        initialCast: cast.value,
        'onUpdate:initialCast': (next: InitialCastDraft[]) => {
          cast.value = next
          void wrapper.setProps({ initialCast: next })
        },
      },
      global: { plugins: [i18n, pinia] },
    })

    // Shows adventure preset NPC hint
    expect(wrapper.text()).toContain('1')

    // Manual add
    await wrapper.get('[data-testid="add-cast-member-btn"]').trigger('click')
    expect(cast.value).toHaveLength(1)

    // Library add
    await wrapper.get('[data-testid="cast-library-select"]').setValue('card-lin')
    await wrapper.get('[data-testid="add-cast-from-library-btn"]').trigger('click')
    expect(cast.value).toHaveLength(2)
    expect(cast.value[1]?.name).toBe('Lin Wanqing')
    expect(cast.value[1]?.card_id).toBe('card-lin')

    // ST card import as NPC
    const stFile = new File(['{"name":"Sakura"}'], 'sakura.json', { type: 'application/json' })
    const fileInput = wrapper.get('input[type="file"]')
    Object.defineProperty(fileInput.element, 'files', { value: [stFile], configurable: true })
    await fileInput.trigger('change')
    await flushPromises()

    expect(mocks.importCards).toHaveBeenCalledTimes(1)
    expect(cast.value).toHaveLength(3)
    expect(cast.value[2]?.name).toBe('Sakura')
    // Protagonist remains untouched
    expect(party[0]?.character_name).toBe('Protagonist Ren')
    expect(wrapper.emitted('refresh-cards')).toHaveLength(1)
    wrapper.unmount()
  })

  it('opens StandingPortraitDrawer in offline draft mode and writes portrait/voice/live2d back to initialCast', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const cast = ref<InitialCastDraft[]>([
      {
        id: 'cast-1',
        name: 'Lin Wanqing',
        persona: 'Calm librarian',
        initial_affection: 15,
      },
    ])
    const wrapper = mount(CreateGalCastStep, {
      props: {
        party: [{ id: 'seat-1', character_name: 'Ren', race: '', class: '', background: '', control: 'human' }],
        cards: [],
        selectedRule: GAL_RULE,
        gameLanguage: 'zh-CN',
        importEmbeddedLore: true,
        initialCast: cast.value,
        'onUpdate:initialCast': (next: InitialCastDraft[]) => {
          cast.value = next
          void wrapper.setProps({ initialCast: next })
        },
      },
      global: { plugins: [i18n, pinia] },
    })

    await wrapper.get('[data-testid="cast-portrait-btn-0"]').trigger('click')
    const drawer = wrapper.get('[data-testid="stub-portrait-drawer"]')
    expect(drawer.attributes('data-name')).toBe('Lin Wanqing')

    await wrapper.get('[data-testid="stub-save-draft-btn"]').trigger('click')
    expect(cast.value[0]?.standing_portrait).toEqual({ kind: 'upload', asset_id: 'sp_heroine_1' })
    expect(cast.value[0]?.standing_portrait_expressions).toEqual({
      happy: { kind: 'upload', asset_id: 'sp_heroine_happy' },
    })
    expect(cast.value[0]?.voice_profile).toBe('edge:zh-CN-XiaoyiNeural')
    expect(cast.value[0]?.live2d_model_url).toBe('/models/lin/lin.model3.json')

    // Serializes into backend-compatible initial_cast payload
    const payload = buildCreateGamePayload(makePayloadInput({ initialCast: cast.value }))
    expect(payload.initial_cast).toEqual([
      {
        name: 'Lin Wanqing',
        persona: 'Calm librarian',
        standing_portrait: { kind: 'upload', asset_id: 'sp_heroine_1' },
        standing_portrait_expressions: { happy: { kind: 'upload', asset_id: 'sp_heroine_happy' } },
        voice_profile: 'edge:zh-CN-XiaoyiNeural',
        initial_affection: 15,
      },
    ])
    wrapper.unmount()
  })

  it('clamps affection integers and omits blank names when serializing initial_cast', () => {
    const serialized = serializeInitialCast([
      { id: '1', name: '   ', persona: 'ignored', initial_affection: 10 },
      { id: '2', name: 'Aoi', persona: 'Bright', initial_affection: 180 },
      { id: '3', name: 'Rei', persona: '', initial_affection: -140 },
    ])
    expect(serialized).toEqual([
      { name: 'Aoi', persona: 'Bright', initial_affection: 100 },
      { name: 'Rei', initial_affection: -100 },
    ])
  })

  it('resolves Lighthouse Summer quick starter only when horizon_strait and gal_narrative exist', () => {
    const starters = resolveQuickStarters(
      [{ world_id: 'horizon_strait', name: 'Horizon Strait' }],
      [GAL_RULE],
      'zh-CN',
    )
    expect(starters).toHaveLength(1)
    expect(starters[0]).toMatchObject({
      id: 'starter-lighthouse-summer',
      worldId: 'horizon_strait',
      ruleId: 'gal_narrative',
      adventureId: 'core:lighthouse_summer',
      playMode: 'gal',
      solo: true,
    })
    expect(resolveQuickStarters([{ world_id: 'default_fantasy', name: 'Fantasy' }], [GAL_RULE], 'zh-CN')).toEqual([])
  })

  it('links ?mode=gal and ?rule=gal in useCreateCatalog to gal_narrative, soloMode=true, storyMode=dialogue', async () => {
    expect(resolveCreateRuleFromQuery({ mode: 'gal' }, [GAL_RULE])).toEqual({ ruleId: 'gal_narrative', isGal: true })
    expect(resolveCreateRuleFromQuery({ rule: 'gal' }, [GAL_RULE])).toEqual({ ruleId: 'gal_narrative', isGal: true })
    expect(resolveCreateRuleFromQuery({ rule: 'other_rule' }, [GAL_RULE, { rule_id: 'other_rule' }])).toEqual({ ruleId: 'other_rule', isGal: false })
    expect(resolveCreateRuleFromQuery({ mode: 'gal' }, [{ rule_id: 'other_rule' }])).toBeNull()

    mocks.routeQuery = { mode: 'gal' }
    mocks.rules.mockResolvedValue({
      rules: [
        { rule_id: 'freeform_fantasy', name: 'Fantasy' },
        GAL_RULE,
      ],
    })
    mocks.worlds.mockResolvedValue({
      templates: [
        { world_id: 'default_fantasy', name: 'Fantasy World', default_rule: 'freeform_fantasy' },
        { world_id: 'horizon_strait', name: 'Horizon Strait', default_rule: 'gal_narrative' },
      ],
    })
    mocks.listCards.mockResolvedValue({ cards: [] })
    mocks.books.mockResolvedValue({ books: [] })

    const pinia = createPinia()
    setActivePinia(pinia)
    let state!: ReturnType<typeof useCreateWizardState>
    let catalog!: ReturnType<typeof useCreateCatalog>
    const Host = defineComponent({
      setup() {
        state = useCreateWizardState()
        catalog = useCreateCatalog(state, {
          discoverRuleBuilderCached: async () => ({ supported: false, quickPresets: [], genericChoices: null }),
          loadWorldLorebooksCached: async () => [],
          invalidateWorldLorebooks: () => {},
          applyGameDefaultsFromSettings: () => {},
        })
        return () => null
      },
    })
    const wrapper = mount(Host, { global: { plugins: [i18n, pinia] } })
    state.soloMode.value = false
    state.storyMode.value = 'prose'

    await catalog.loadOptions()
    await flushPromises()

    expect(state.selectedRuleId.value).toBe('gal_narrative')
    expect(state.soloMode.value).toBe(true)
    expect(state.storyMode.value).toBe('dialogue')

    // Switching rule manually to gal_narrative also promotes storyMode from prose -> dialogue
    state.selectedRuleId.value = 'freeform_fantasy'
    await flushPromises()
    state.storyMode.value = 'prose'
    state.selectedRuleId.value = 'gal_narrative'
    await flushPromises()
    expect(state.storyMode.value).toBe('dialogue')
    expect(state.soloMode.value).toBe(true)

    wrapper.unmount()
  })
})
