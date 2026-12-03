import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CreateView from '../src/features/create/CreateView.vue'
import { i18n } from '../src/i18n'
import { clearAllCreateDraftsForTests, loadCreateDraft, setCreateDraftSession } from '../src/features/create/createDraft'

const mocks = vi.hoisted(() => ({
  route: { query: {} as Record<string, string> },
  router: { push: vi.fn(), resolve: vi.fn(() => ({ href: '/adventures' })) },
  adventures: [] as Array<Record<string, unknown>>,
  templates: [] as Array<Record<string, unknown>>,
}))

/** 一个 FU 形态的冒险：自带世界由模组生成，包里没有 recommended_world_id 对应的世界。 */
const MODULE_ADVENTURE = {
  adventure_id: 'press_start',
  version: '1.0.0',
  format: 'diceframe:adventure-graph-v2',
  world_policy: 'portable',
  recommended_world_id: 'press_start',
  required_runtime: { id: 'fu:core', minimum_version: 1 },
  name: '冒险开始（Press Start）',
  summary: '飞空艇坠落梅基多巨坑',
  estimated_minutes: 60,
  compatibility: 'compatible',
  incompatibility_reasons: [],
  directory_id: 'press_start',
  source: 'custom',
  source_kind: 'plugin',
  source_id: 'fu-adventures',
  custom: true,
}

const GREYMOOR = { world_id: 'greymoor', world_name: '灰沼边境', default_rule: 'dnd2024_srd' }

/** 同一个 adventure_id 出现在两个内容包里：身份必须带来源，不能只认 id。 */
const DUPLICATE_A = {
  ...MODULE_ADVENTURE,
  adventure_id: 'shared:story',
  name: '共同故事 · A',
  source_id: 'mod-a',
  world_policy: 'fixed',
  recommended_world_id: 'world_a',
  required_runtime: { id: 'core:dnd2024', minimum_version: 1 },
}
const DUPLICATE_B = {
  ...DUPLICATE_A,
  name: '共同故事 · B',
  source_id: 'mod-b',
  recommended_world_id: 'world_b',
}
const WORLD_A = { world_id: 'world_a', world_name: '模组 A 世界', default_rule: 'dnd2024_srd' }
const WORLD_B = { world_id: 'world_b', world_name: '模组 B 世界', default_rule: 'dnd2024_srd' }

vi.mock('vue-router', () => ({ useRoute: () => mocks.route, useRouter: () => mocks.router }))
vi.mock('../src/stores/useSettingsStore', () => ({
  useSettingsStore: () => ({ config: {}, error: '', load: vi.fn().mockResolvedValue(undefined) }),
}))
vi.mock('../src/composables/useToast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}))
vi.mock('../src/api/sceneImages', () => ({
  resolveSceneImageUrl: vi.fn().mockResolvedValue(''),
  revokeSceneImageUrl: vi.fn(),
  uploadSceneImage: vi.fn(),
  sceneImageStyle: vi.fn(() => ({})),
  sceneImageCandidates: vi.fn((primary: unknown, variants: unknown[] = []) => primary ? [primary, ...variants] : variants),
  pickSceneImageReference: vi.fn((primary: unknown, variants: unknown[]) => primary || variants[0]),
}))
vi.mock('../src/api/mapBackgrounds', () => ({ mapBackgroundSelection: vi.fn(() => null), uploadMapBackground: vi.fn() }))
vi.mock('../src/api/client', () => ({
  api: vi.fn(async (path: string) => {
    if (path.startsWith('/world-templates')) {
      return { templates: mocks.templates }
    }
    if (path.startsWith('/rules?')) {
      return {
        rules: [
          { rule_id: 'dnd2024_srd', rule_name: 'D&D 2024', ruleset_runtime: { id: 'core:dnd2024', version: 1, capabilities: { character_builder: 'professional', adventure_formats: ['diceframe:adventure-graph-v2'] } } },
          { rule_id: 'fabula_ultima', rule_name: '最终物语 Fabula Ultima', ruleset_runtime: { id: 'fu:core', version: 1, capabilities: { character_builder: 'legacy', adventure_formats: ['diceframe:adventure-graph-v2'] } } },
        ],
      }
    }
    if (path === '/worlds') return { worlds: [] }
    if (path.startsWith('/lorebooks?')) return { books: [] }
    if (path === '/character-cards') return { cards: [] }
    if (path.startsWith('/adventures')) return { ok: true, adventures: mocks.adventures }
    if (path.startsWith('/modules/fu-adventures/lorebooks')) return { ok: true, lorebooks: [] }
    if (path.startsWith('/config')) return { ok: true }
    return { ok: true }
  }),
  errorMessage: (error: unknown) => String(error),
  apiBlob: vi.fn(),
}))
vi.mock('../src/api/modules', () => ({
  moduleApi: {
    list: vi.fn().mockResolvedValue({
      modules: [
        { id: 'fu-adventures', name: '最终物语：起始冒险' },
        { id: 'mod-a', name: '内容包 A' },
        { id: 'mod-b', name: '内容包 B' },
      ],
    }),
  },
}))

const stubs = {
  CharacterWizard: true, CharacterCardPicker: true, PortraitImage: true, AdventureSceneImagePicker: true,
  MapBackgroundPicker: true, RulesetExperienceHost: true, AdventureLaunchSummary: true,
}

async function pickPlayModeAdventure(wrapper: ReturnType<typeof mount>) {
  await wrapper.get('.create-play-mode button:nth-of-type(2)').trigger('click')
  await flushPromises()
  return wrapper.get('.create-adventure-select-row select')
}

async function pickModuleAdventure(wrapper: ReturnType<typeof mount>) {
  const adventureSelect = await pickPlayModeAdventure(wrapper)
  await adventureSelect.setValue(JSON.stringify(['plugin', 'fu-adventures', 'press_start']))
  await flushPromises()
  await flushPromises()
}

describe('CreateView 确认页的模组世界', () => {
  beforeEach(() => {
    mocks.adventures = [MODULE_ADVENTURE]
    mocks.templates = [GREYMOOR]
    mocks.route.query = {}
  })
  afterEach(() => {
    clearAllCreateDraftsForTests()
    setCreateDraftSession(null)
    mocks.router.push.mockReset()
  })

  it('冒险自带世界时，封面标题不再沿用上一个世界模板的名字', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    expect(vm.world).toBe('greymoor')
    expect(vm.activeRule).toBe('dnd2024_srd')

    await pickModuleAdventure(wrapper)

    // 选完模组：规则切到 FU，世界仍是旧模板（提交时由 effectiveWorldId 覆盖）。
    expect(vm.activeRule).toBe('fabula_ultima')
    expect(vm.playMode).toBe('adventure')

    vm.step = 4
    await flushPromises()

    const stage = wrapper.get('.create-confirm-stage')
    // 封面标题：过去回落到 selectedTemplateWorldName，显示成"灰沼边境"。
    expect(wrapper.get('.create-confirm-cover').text()).toContain('冒险开始（Press Start）')
    const cells = stage.get('.create-confirm-grid').findAll('article').map(item => item.text())
    expect(cells[0]).toContain('冒险开始（Press Start）')
    expect(cells[0]).not.toContain('灰沼边境')
    expect(cells[1]).toContain('最终物语 Fabula Ultima')
    // 模组世界没有额外资料册，不能再说"沿用当前世界的资料册"。
    expect(cells[0]).toContain('世界由模组自带')
    wrapper.unmount()
  })

  it('自由冒险仍按所选世界模板呈现封面与资料册', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.step = 4
    await flushPromises()
    expect(wrapper.get('.create-confirm-cover').text()).toContain('灰沼边境')
    const cells = wrapper.get('.create-confirm-grid').findAll('article').map(item => item.text())
    expect(cells[0]).toContain('灰沼边境')
    expect(cells[0]).toContain('沿用当前世界的资料册')
    wrapper.unmount()
  })
})

describe('CreateView 的冒险来源身份', () => {
  beforeEach(() => {
    mocks.adventures = [DUPLICATE_A, DUPLICATE_B]
    mocks.templates = [GREYMOOR, WORLD_A, WORLD_B]
    mocks.route.query = {}
  })
  afterEach(() => {
    clearAllCreateDraftsForTests()
    setCreateDraftSession(null)
    mocks.router.push.mockReset()
  })

  it('同一个 adventure_id 在两个内容包里时按来源选中对应的那一份', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    const adventureSelect = await pickPlayModeAdventure(wrapper)
    await adventureSelect.setValue(JSON.stringify(['plugin', 'mod-b', 'shared:story']))
    await flushPromises()
    await flushPromises()

    expect(vm.moduleId).toBe('mod-b')
    expect(vm.adventureChoice).toBe(JSON.stringify(['plugin', 'mod-b', 'shared:story']))
    expect(vm.world).toBe('world_b')
    const panel = wrapper.get('[data-testid="create-module-world"]').text()
    expect(panel).toContain('模组 B 世界')
    expect(panel).not.toContain('模组 A 世界')
    wrapper.unmount()
  })

  it('fixed 推荐世界缺失时不静默换世界，而是保留选择并给出可解释状态', async () => {
    i18n.global.locale.value = 'zh-CN'
    mocks.templates = [GREYMOOR, WORLD_B]
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    const adventureSelect = await pickPlayModeAdventure(wrapper)
    // 缺失推荐世界的冒险仍在列表里（可见、可选），不会因为世界没装而被隐藏，
    // 并且选项本身说明缺的是哪个世界。
    const options = adventureSelect.findAll('option').map(option => option.text())
    expect(options.some(text => text.includes('共同故事 · A') && text.includes('需先安装世界：world_a'))).toBe(true)
    expect(options.some(text => text.includes('共同故事 · B') && text.includes('模组 B 世界'))).toBe(true)
    await adventureSelect.setValue(JSON.stringify(['plugin', 'mod-a', 'shared:story']))
    await flushPromises()
    await flushPromises()

    expect(vm.world).toBe('greymoor')
    expect(vm.adventureIssue).toBe('adventureWorldMissing')
    const panel = wrapper.get('[data-testid="create-module-world"]').text()
    expect(panel).toContain('world_a')
    expect(panel).not.toContain('灰沼边境')
    expect(wrapper.text()).toContain('该世界尚未安装')
    wrapper.unmount()
  })

  it('portable 冒险在推荐世界已安装时显示的世界名与本局实际世界一致', async () => {
    i18n.global.locale.value = 'zh-CN'
    mocks.adventures = [{ ...DUPLICATE_B, world_policy: 'portable' }]
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    const adventureSelect = await pickPlayModeAdventure(wrapper)
    await adventureSelect.setValue(JSON.stringify(['plugin', 'mod-b', 'shared:story']))
    await flushPromises()
    await flushPromises()
    expect(vm.world).toBe('world_b')
    expect(wrapper.get('[data-testid="create-module-world"]').text()).toContain('模组 B 世界')

    // portable 包允许留在别的已安装世界：显示名必须跟本局实际提交的世界一致。
    vm.world = 'greymoor'
    await flushPromises()
    expect(vm.effectiveWorldId).toBe('greymoor')
    expect(wrapper.get('[data-testid="create-module-world"] b').text()).toContain('灰沼边境')
    expect(wrapper.get('[data-testid="create-module-world"] b').text()).not.toContain('模组 B 世界')
    // 推荐世界只作为说明保留，不能冒充本局世界。
    expect(wrapper.get('[data-testid="create-module-world"] small').text()).toContain('推荐世界')
    wrapper.unmount()
  })

  it('草稿恢复保留冒险的来源，不会退化成同 id 的另一个来源', async () => {
    i18n.global.locale.value = 'zh-CN'
    const first = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const adventureSelect = await pickPlayModeAdventure(first)
    await adventureSelect.setValue(JSON.stringify(['plugin', 'mod-b', 'shared:story']))
    await flushPromises()
    await flushPromises()
    const saved = loadCreateDraft({ source: JSON.stringify(['world', 'direct']), seed: '' })
    expect(saved?.adventureChoice).toBe(JSON.stringify(['plugin', 'mod-b', 'shared:story']))
    first.unmount()

    const second = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    await flushPromises()
    const vm = second.vm as any
    expect(vm.adventureChoice).toBe(JSON.stringify(['plugin', 'mod-b', 'shared:story']))
    expect(vm.moduleId).toBe('mod-b')
    second.unmount()
  })
})