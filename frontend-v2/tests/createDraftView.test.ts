import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CreateView from '../src/features/create/CreateView.vue'
import { i18n } from '../src/i18n'
import { clearAllCreateDraftsForTests, loadCreateDraft, setCreateDraftSession } from '../src/features/create/createDraft'

const mocks = vi.hoisted(() => ({
  route: { query: { return_to: 'library', adventure_id: 'core:story', module_id: 'core' } as Record<string, string> },
  router: { push: vi.fn(), resolve: vi.fn(() => ({ href: '/adventures' })) },
  apiPaths: [] as string[],
  // 置为 true 时规则详情请求永不返回，用来验证页面就绪不被它挡住。
  hangRuleDetail: false,
  // 按规则 id 覆盖 /rules/<id> 的响应，用于构造乱序/失败/挂起等时序场景。
  ruleDetailOverrides: {} as Record<string, () => Promise<unknown>>,
}))

vi.mock('vue-router', () => ({ useRoute: () => mocks.route, useRouter: () => mocks.router }))
vi.mock('../src/stores/useSettingsStore', () => ({ useSettingsStore: () => ({ config: {}, error: '', load: vi.fn().mockResolvedValue(undefined) }) }))
vi.mock('../src/composables/useToast', () => ({ useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }) }))
vi.mock('../src/api/sceneImages', () => ({
  resolveSceneImageUrl: vi.fn().mockResolvedValue(''),
  revokeSceneImageUrl: vi.fn(),
  uploadSceneImage: vi.fn(),
  sceneImageStyle: vi.fn(() => ({})),
  sceneImageCandidates: vi.fn((primary, variants = []) => primary ? [primary, ...variants] : variants),
  pickSceneImageReference: vi.fn((primary, variants = []) => primary || variants[0]),
}))
vi.mock('../src/api/mapBackgrounds', () => ({ mapBackgroundSelection: vi.fn(() => null), uploadMapBackground: vi.fn() }))
vi.mock('../src/api/client', () => ({ api: vi.fn(async (path: string) => {
  mocks.apiPaths.push(path)
  if (path.startsWith('/world-templates')) return { templates: [{ world_id: 'greymoor', world_name: '灰沼', default_rule: 'dnd2024_srd' }] }
  if (path.startsWith('/rules?')) return { rules: [
    { rule_id: 'dnd2024_srd', rule_name: 'D&D', ruleset_runtime: { id: 'core:dnd2024', version: 1, capabilities: { character_builder: 'professional', adventure_formats: ['diceframe:adventure-graph-v2'] } } },
    { rule_id: 'dnd5e', rule_name: 'D&D 5e 轻量规则' },
    { rule_id: 'gal_narrative', rule_name: 'GAL Narrative Preview' },
  ] }
  if (path.startsWith('/rules/') && mocks.hangRuleDetail) return new Promise(() => {})
  if (path.startsWith('/rules/')) {
    const ruleId = decodeURIComponent(path.slice('/rules/'.length).split('?')[0])
    const override = mocks.ruleDetailOverrides[ruleId]
    if (override) return override()
  }
  if (path.startsWith('/rules/dnd5e?')) return { ok: true, rule: {
    rule_id: 'dnd5e',
    rule_name: 'D&D 5e 轻量规则',
    attribute_points: 72,
    attributes: [
      { key: 'str', name: '力量', min: 3, max: 20 },
      { key: 'dex', name: '敏捷', min: 3, max: 20 },
    ],
  } }
  if (path.startsWith('/rules/gal_narrative?')) return { ok: true, rule: {
    rule_id: 'gal_narrative',
    rule_name: 'GAL Narrative Preview',
    attribute_points: 0,
    attributes: [],
  } }
  if (path === '/worlds') return { worlds: [] }
  if (path.startsWith('/lorebooks?')) return { books: [
    { id: 'world:greymoor', name: '灰沼基础资料', enabled: true, entry_count: 4, bindings: [{ scope_kind: 'world', scope_id: 'greymoor', role: 'primary' }] },
    { id: 'npc', name: '港口人物', enabled: true, entry_count: 0, bindings: [{ scope_kind: 'world', scope_id: 'greymoor' }] },
  ] }
  if (path === '/character-cards') return { cards: [] }
  if (path.startsWith('/adventures')) return { ok: true, adventures: [{ adventure_id: 'core:story', source_kind: 'plugin', source_id: 'core', format: 'diceframe:adventure-graph-v2', required_runtime: { id: 'core:dnd2024', minimum_version: 1 }, world_policy: 'portable', compatibility: 'compatible', name: 'Core story' }] }
  if (path.startsWith('/config')) return { ok: true }
  return { ok: true }
}), errorMessage: (error: unknown) => String(error), apiBlob: vi.fn() }))
vi.mock('../src/api/modules', () => ({ moduleApi: { list: vi.fn().mockResolvedValue({ modules: [] }) } }))

const stubs = {
  CharacterWizard: true, CharacterCardPicker: true, PortraitImage: true, AdventureSceneImagePicker: true,
  MapBackgroundPicker: true, RulesetExperienceHost: true, AdventureLaunchSummary: true,
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

describe('CreateView draft restoration', () => {
  afterEach(() => {
    clearAllCreateDraftsForTests()
    setCreateDraftSession(null)
    mocks.router.push.mockReset()
    mocks.route.query = { return_to: 'library', adventure_id: 'core:story', module_id: 'core' }
    mocks.hangRuleDetail = false
    mocks.ruleDetailOverrides = {}
  })

  it('keeps GAL in the rule selector without a separate experimental checkbox', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const ruleSettings = wrapper.get('details.create-rule-settings')
    expect(ruleSettings.find('input[type=checkbox]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('GAL 预览（实验性）')
    expect(wrapper.text()).not.toContain('尚无好感度、路线与结局')
    const ruleSelect = ruleSettings.get('select')
    expect(ruleSelect.find('option[value="gal_narrative"]').exists()).toBe(true)
    await ruleSelect.setValue('gal_narrative')
    await flushPromises()
    expect(ruleSettings.get('summary').text()).toContain('GAL Narrative Preview')
    expect((ruleSelect.element as HTMLSelectElement).value).toBe('gal_narrative')
    wrapper.unmount()
  })

  it('defaults to compact rule and book summaries while keeping their choices available', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const ruleSettings = wrapper.get('details.create-rule-settings')
    const bookSettings = wrapper.get('details.create-lorebook-summary')
    expect(ruleSettings.attributes('open')).toBeUndefined()
    expect(ruleSettings.get('summary').text()).toContain('D&D')
    expect(bookSettings.attributes('open')).toBeUndefined()
    expect(bookSettings.get('summary').text()).toContain('已选 2 册')
    expect(wrapper.text()).not.toContain('当前规则没有兼容的冒险能力')
    expect(wrapper.find('.create-source-summary').exists()).toBe(false)
    expect(wrapper.get('.create-play-mode').element.compareDocumentPosition(wrapper.get('.create-world-source').element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    await ruleSettings.get('summary').trigger('click')
    await bookSettings.get('summary').trigger('click')
    await bookSettings.get('input[type=checkbox]').setValue(false)
    await flushPromises()
    expect(bookSettings.get('summary').text()).toContain('已选 1 册')
    expect((wrapper.vm as any).selectedBookIds).toEqual(['npc'])
    await bookSettings.get('[data-testid=lore-source-mode]').setValue('__blank__')
    await flushPromises()
    expect((wrapper.vm as any).loreChoice).toBe('__blank__')
    expect(bookSettings.get('summary').text()).toContain('新世界')
    wrapper.unmount()
  })

  it('sends a package world to its pack page instead of a world the library cannot open', async () => {
    // 内容包世界（如 frost_pass）只在 /world-templates 里，`/worlds` 没有它；
    // 「编辑这个世界的资料册」跳 ?world= 会落到「世界不存在或当前不可用」。
    mocks.route.query = { adventure_id: 'core:story', module_id: 'core' }
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const footer = wrapper.get('details.create-lorebook-summary footer')
    expect(footer.text()).toContain('查看包内资料')
    expect(footer.text()).not.toContain('编辑这个世界的资料册')
    wrapper.unmount()
  })

  it('keeps STEP labels and the current mode, rule and party size in the side rail', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    expect(wrapper.findAll('.create-step-rail__item small').map(item => item.text())).toEqual(['STEP 01', 'STEP 02', 'STEP 03', 'STEP 04'])
    expect(wrapper.find('.create-rail-summary').text()).toContain('D&D')
    const vm = wrapper.vm as any
    vm.solo = false
    vm.characters = [{ character_name: '调查员' }, { character_name: '同伴' }]
    await flushPromises()
    expect(wrapper.find('.create-rail-summary').text()).toContain('多人')
    expect(wrapper.find('.create-rail-summary [data-testid="create-rail-party-count"]').text()).toBe('2')
    expect(wrapper.find('.content-page-heading-kicker').text()).toBe('NEW GAME')
    wrapper.unmount()
  })

  it('restores step, selected adventure, character control and professional fields on remount without a password', async () => {
    const first = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = first.vm as any
    const nameInput = first.find('.create-config-surface input')
    await nameInput.setValue('灰沼回归草稿')
    await first.find('.create-launch-advanced input').setValue('typed-seed')
    vm.step = 3
    vm.playMode = 'adventure'
    vm.adventureChoice = '["plugin","core","core:story"]'
    vm.characters = [{ character_name: '专业角色', portrait: { kind: 'seed', value: 'portrait' }, ruleset_character: { build: { level: 1 } }, identity: {}, attributes: {}, skills: [] }]
    vm.cardControl = ['ai']
    vm.roomPassword = 'never-save-this'
    vm.mapBackgroundChoice = 'upload'
    vm.sceneImageFile = new File(['scene'], 'scene.png', { type: 'image/png' })
    vm.mapBackgroundFile = new File(['map'], 'map.png', { type: 'image/png' })
    vm.gameLanguage = 'en'
    await flushPromises()
    mocks.route.query = {}
    first.unmount()

    mocks.route.query = { return_to: 'library', adventure_id: 'core:story', module_id: 'core' }
    mocks.apiPaths = []
    const second = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const restored = second.vm as any
    expect(restored.step).toBe(3)
    expect(restored.name).toBe('灰沼回归草稿')
    expect(restored.adventureChoice).toBe('["plugin","core","core:story"]')
    expect(restored.characters[0].character_name).toBe('专业角色')
    expect(restored.characters[0].ruleset_character.build.level).toBe(1)
    expect(restored.cardControl[0]).toBe('ai')
    expect(restored.roomPassword).toBe('')
    expect(restored.seed).toBe('typed-seed')
    expect(restored.mapBackgroundChoice).toBe('upload')
    expect(restored.sceneImageFile?.name).toBe('scene.png')
    expect(restored.mapBackgroundFile?.name).toBe('map.png')
    expect(mocks.apiPaths.some(path => path.includes('world-templates?language=en'))).toBe(true)
    expect(mocks.router.push).not.toHaveBeenCalled()
    second.unmount()
  })

  it('does not reuse a draft for a different canonical adventure source', async () => {
    const first = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    await first.find('.create-config-surface input').setValue('只属于 Core')
    await flushPromises()
    first.unmount()
    mocks.route.query = { return_to: 'library', adventure_id: 'other:story', module_id: 'other' }
    const other = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    expect((other.vm as any).name).toBe('')
    other.unmount()
  })

  it('restores a generated AI rule without preparing another rule', async () => {
    const first = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = first.vm as any
    vm.mode = 'ai'
    vm.aiPrompt = '自定义规则世界'
    vm.aiRule = 'dnd2024_srd'
    vm.aiAutoRule = true
    await flushPromises()
    vm.aiGeneratedRule = { rule_id: 'generated:custom', rule_name: '自定义规则', ruleset_runtime: { id: 'custom', version: 1, capabilities: {} } }
    await flushPromises()
    first.unmount()
    expect(loadCreateDraft({ source: JSON.stringify(['adventure', 'core', 'core:story']), seed: '' })?.aiGeneratedRule?.rule_id).toBe('generated:custom')
    mocks.route.query = { return_to: 'library', adventure_id: 'core:story', module_id: 'core' }
    const second = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const restored = second.vm as any
    expect(restored.aiGeneratedRule.rule_id).toBe('generated:custom')
    expect(restored.activeRule).toBe('generated:custom')
    second.unmount()
  })

  it('drops a legacy professional card when its review builder is canceled', async () => {
    i18n.global.locale.value = 'en'
    const rulesetBuilder = {
      template: '<button data-testid="ruleset-cancel" @click="$emit(\'cancel\')">Cancel</button>',
      emits: ['cancel'],
    }
    const wrapper = mount(CreateView, {
      global: {
        plugins: [i18n],
        stubs: { ...stubs, RulesetExperienceHost: rulesetBuilder },
      },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.characters = [{
      character_name: 'Legacy card',
      identity: {},
      attributes: { str: 10 },
      skills: [],
    }]
    vm.openWizard(0)
    await flushPromises()
    expect(vm.showRulesetBuilder).toBe(true)

    await wrapper.get('[data-testid="ruleset-cancel"]').trigger('click')
    expect(vm.characters).toHaveLength(0)
    expect(vm.showRulesetBuilder).toBe(false)
    wrapper.unmount()
  })

  it('keeps a canonical professional card when editing is canceled', async () => {
    i18n.global.locale.value = 'en'
    const rulesetBuilder = {
      template: '<button data-testid="ruleset-cancel" @click="$emit(\'cancel\')">Cancel</button>',
      emits: ['cancel'],
    }
    const wrapper = mount(CreateView, {
      global: {
        plugins: [i18n],
        stubs: { ...stubs, RulesetExperienceHost: rulesetBuilder },
      },
    })
    await flushPromises()
    const vm = wrapper.vm as any
    const canonicalCard = {
      character_name: 'Canonical card',
      identity: {},
      attributes: { str: 10 },
      skills: [],
      ruleset_character: { build: { level: 1 }, rule_binding: { rule_id: 'dnd2024_srd' } },
    }
    vm.characters = [canonicalCard]
    vm.openWizard(0)
    await flushPromises()
    await wrapper.get('[data-testid="ruleset-cancel"]').trigger('click')

    expect(vm.characters).toHaveLength(1)
    expect(vm.characters[0].character_name).toBe('Canonical card')
    expect(vm.characters[0].ruleset_character).toEqual(canonicalCard.ruleset_character)
    wrapper.unmount()
  })

  it('returns a restored legacy card to professional review before confirming or posting creation', async () => {
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.characters = [{ character_name: 'Legacy draft', identity: {}, attributes: { str: 10 }, skills: [] }]
    vm.step = 3
    await vm.nextStep()
    expect(vm.step).toBe(3)
    expect(vm.showRulesetBuilder).toBe(true)
    expect(vm.error).toContain(i18n.global.t('apiErrors.PROFESSIONAL_CHARACTER_BLUEPRINT_REQUIRED'))
    vm.showRulesetBuilder = false
    vm.step = 4
    mocks.apiPaths.length = 0
    await vm.create()
    expect(vm.step).toBe(3)
    expect(vm.showRulesetBuilder).toBe(true)
    expect(mocks.apiPaths).not.toContain('/games/create')
    wrapper.unmount()
  })

  it('reloads ruleDetail and attribute schema after restoring a saved draft', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const first = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = first.vm as any
    vm.selectRule('dnd5e')
    vm.step = 3
    vm.characters = [{
      character_name: '草稿角色',
      identity: {},
      attributes: { str: 18, dex: 18 },
      skills: [],
    }]
    await flushPromises()
    first.unmount()

    mocks.apiPaths.length = 0
    const second = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const restored = second.vm as any
    expect(restored.activeRule).toBe('dnd5e')
    expect(mocks.apiPaths.some(path => path.startsWith('/rules/dnd5e?'))).toBe(true)
    expect(restored.ruleDetail?.rule_id).toBe('dnd5e')
    expect(restored.ruleAttrs).toHaveLength(2)
    expect(restored.attrTotal).toBe(72)
    second.unmount()
  })

  it('keeps the newest rule detail when responses arrive out of order', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const galRequest = deferred<unknown>()
    const dndRequest = deferred<unknown>()
    mocks.ruleDetailOverrides.gal_narrative = () => galRequest.promise
    mocks.ruleDetailOverrides.dnd5e = () => dndRequest.promise

    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.selectRule('gal_narrative')
    await flushPromises()
    expect(mocks.apiPaths.some(path => path.startsWith('/rules/gal_narrative?'))).toBe(true)

    // 切到 B 后 B 先返回、A 后返回：A 的迟到响应不能覆盖 B。
    vm.selectRule('dnd5e')
    await flushPromises()
    dndRequest.resolve({ ok: true, rule: { rule_id: 'dnd5e', attributes: [] } })
    await flushPromises()
    expect(vm.ruleDetail?.rule_id).toBe('dnd5e')

    galRequest.resolve({ ok: true, rule: { rule_id: 'gal_narrative', attributes: [] } })
    await flushPromises()
    expect(vm.ruleDetail?.rule_id).toBe('dnd5e')
    wrapper.unmount()
  })

  it('clears stale ruleDetail immediately while the new rule request is in flight', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.selectRule('dnd5e')
    await flushPromises()
    expect(vm.ruleDetail?.rule_id).toBe('dnd5e')

    const galRequest = deferred<unknown>()
    mocks.ruleDetailOverrides.gal_narrative = () => galRequest.promise
    vm.selectRule('gal_narrative')
    await flushPromises()

    // 新规则详情还没到：旧规则的 ruleDetail 必须已被清空，避免向导拿旧 schema
    // 误判新规则。
    expect(vm.ruleDetail).toBeNull()
    expect(mocks.apiPaths.some(path => path.startsWith('/rules/gal_narrative?'))).toBe(true)

    galRequest.resolve({ ok: true, rule: { rule_id: 'gal_narrative', attributes: [] } })
    await flushPromises()
    expect(vm.ruleDetail?.rule_id).toBe('gal_narrative')
    wrapper.unmount()
  })

  it('reuses an in-flight rule detail request instead of discarding it', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const first = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = first.vm as any
    vm.selectRule('dnd5e')
    vm.step = 3
    vm.characters = [{
      character_name: '草稿角色',
      identity: {},
      attributes: { str: 18, dex: 18 },
      skills: [],
    }]
    await flushPromises()
    first.unmount()

    const request = deferred<unknown>()
    let attempts = 0
    mocks.ruleDetailOverrides.dnd5e = () => { attempts += 1; return request.promise }

    const second = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const restored = second.vm as any
    expect(attempts).toBe(1)

    // 草稿恢复后的请求仍在路上：此时打开向导必须复用它，不能再发一次把
    // 它的响应判定为过期。
    restored.openLegacyWizard()
    await flushPromises()
    expect(attempts).toBe(1)

    request.resolve({ ok: true, rule: { rule_id: 'dnd5e', attributes: [] } })
    await flushPromises()
    expect(restored.ruleDetail?.rule_id).toBe('dnd5e')
    second.unmount()
  })

  it('re-fetches ruleDetail from openLegacyWizard after a restore fetch failure', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const first = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = first.vm as any
    vm.selectRule('dnd5e')
    vm.step = 3
    vm.characters = [{
      character_name: '草稿角色',
      identity: {},
      attributes: { str: 18, dex: 18 },
      skills: [],
    }]
    await flushPromises()
    first.unmount()

    let attempts = 0
    mocks.ruleDetailOverrides.dnd5e = () => {
      attempts += 1
      if (attempts === 1) return Promise.reject(new Error('rule detail unavailable'))
      return Promise.resolve({
        ok: true,
        rule: {
          rule_id: 'dnd5e',
          attribute_points: 72,
          attributes: [
            { key: 'str', name: '力量', min: 3, max: 20 },
            { key: 'dex', name: '敏捷', min: 3, max: 20 },
          ],
        },
      })
    }

    mocks.apiPaths.length = 0
    const second = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const restored = second.vm as any
    expect(restored.activeRule).toBe('dnd5e')
    expect(attempts).toBe(1)
    expect(restored.ruleDetail).toBeNull()

    // 恢复时补拉失败不能把向导永久锁在 pending；打开向导应能重新拿到详情。
    restored.openLegacyWizard()
    await flushPromises()
    expect(attempts).toBe(2)
    expect(restored.ruleDetail?.rule_id).toBe('dnd5e')
    expect(restored.ruleAttrs).toHaveLength(2)
    second.unmount()
  })

  it('does not hold the page behind a rule detail request that never answers', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const first = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    ;(first.vm as any).selectRule('dnd5e')
    ;(first.vm as any).step = 3
    await flushPromises()
    first.unmount()

    // 恢复草稿后要补拉规则详情；`api()` 没有超时，这一次请求可以永远不返回。
    mocks.hangRuleDetail = true
    const second = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const restored = second.vm as any
    expect(restored.activeRule).toBe('dnd5e')
    expect(restored.ruleDetail).toBeNull()
    expect(restored.catalogueReady).toBe(true)
    expect(restored.draftReady).toBe(true)
    second.unmount()
  })

  it('preserves zero attribute_points for attributeless rules instead of falling back to 60', async () => {
    mocks.route.query = {}
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CreateView, { global: { plugins: [i18n], stubs } })
    await flushPromises()
    const vm = wrapper.vm as any
    vm.selectRule('gal_narrative')
    await flushPromises()
    expect(vm.ruleAttrs).toEqual([])
    expect(vm.attrTotal).toBe(0)
    wrapper.unmount()
  })
})
