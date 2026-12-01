import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import CreatorStudioView from '../src/features/creator/CreatorStudioView.vue'
import CreatorAssistantPanel from '../src/features/creator/CreatorAssistantPanel.vue'
import { creatorApi } from '../src/api/creator'
import { moduleApi } from '../src/api/modules'
import { pluginApi } from '../src/api/plugins'

let testRouter: ReturnType<typeof createRouter> | null = null

const manuscriptProject = {
  id: 'project-ctest123', name: '测试冒险', revision: 3, digest: 'sha256:x',
  undo: { to_revision: 2 },
  files: {
    'plugin.json': JSON.stringify({ id: 'ctest', name: '测试冒险', version: '0.1.0', kind: 'adventure', plugin_type: 'content-pack' }),
    'manuscript/01-opening.md': '# 测试冒险\n\n## 第一幕\n\n### 场景 1\n\n正文。\n',
    'content/npcs/guide.json': '{"kind":"npc","id":"guide","name":"向导"}',
    'README.md': '# 测试冒险',
    'adventures/pack/manifest.json': JSON.stringify({ schema_version: 1, adventure_id: 'plugin:ctest', version: '0.1.0', format: 'diceframe:adventure-graph-v2', world_policy: 'portable', required_runtime: { id: 'core:dnd2024', minimum_version: 1 }, default_locale: 'zh-CN', supported_locales: ['zh-CN'] }),
  },
}

describe('CreatorStudioView unified workbench', () => {
  beforeEach(() => {
    vi.spyOn(creatorApi, 'read').mockResolvedValue({ ok: true, project: manuscriptProject as never })
    vi.spyOn(creatorApi, 'compile').mockResolvedValue({ ok: true, references: [] } as never)
  })

  async function render() {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/creator', name: 'creator', component: { template: '<div />' } },
        { path: '/creator/studio/:projectId', name: 'creator-studio', component: { template: '<div />' } },
        { path: '/create', name: 'create', component: { template: '<div />' } },
        { path: '/play', name: 'play', component: { template: '<div />' } },
      ],
    })
    await router.push('/creator/studio/project-ctest123')
    testRouter = router
    const wrapper = mount(CreatorStudioView, {
      global: { plugins: [i18n, router], stubs: { CreatorAssistantPanel: true, SubmissionWizard: true } },
    })
    await flushPromises()
    return wrapper
  }

  it('renders nav, manuscript center and AI rail without dual mode toggle', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = await render()
    expect(wrapper.find('.wb-nav').exists()).toBe(true)
    expect(wrapper.find('.wb-kind').text()).toBe('冒险')
    expect(wrapper.find('.ms-workspace').exists()).toBe(true)
    expect(wrapper.find('.wb-ai').exists()).toBe(true)
    expect(wrapper.find('.studio-mode-toggle').exists()).toBe(false)
  })

  it('switches to overview and source via the unified nav', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = await render()
    const rows = wrapper.findAll('.wb-row')
    await rows[0].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('内容总览')
    // An entity (npc) now opens a schema form, not raw source.
    const entityRow = wrapper.findAll('.wb-row').find(row => row.text().includes('guide'))
    expect(entityRow).toBeTruthy()
    await entityRow!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.schema-form').exists()).toBe(true)
    // 编辑源码 on the entity opens the raw source for that path.
    const editSource = wrapper.findAll('.cw-head .cw-btn').find(btn => btn.text().includes('编辑源码'))
    expect(editSource).toBeTruthy()
    await editSource!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cw-code').exists()).toBe(true)
    // 返回表格 brings the structured form back.
    const backToForm = wrapper.findAll('.cw-head .cw-btn').find(btn => btn.text().includes('返回表格'))
    expect(backToForm).toBeTruthy()
    await backToForm!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.schema-form').exists()).toBe(true)
    // README opens a Markdown doc: preview first, then edit, then source.
    const readmeRow = wrapper.findAll('.wb-row').find(row => row.text().includes('说明文档'))
    expect(readmeRow).toBeTruthy()
    await readmeRow!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cw-docpreview').exists()).toBe(true)
    const editDoc = wrapper.findAll('.cw-head .cw-btn').find(btn => btn.text() === '编辑')
    expect(editDoc).toBeTruthy()
    await editDoc!.trigger('click')
    await flushPromises()
    expect(wrapper.find('textarea.cw-codeedit').exists()).toBe(true)
    const editReadmeSource = wrapper.findAll('.cw-head .cw-btn').find(btn => btn.text().includes('编辑源码'))
    expect(editReadmeSource).toBeTruthy()
    await editReadmeSource!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cw-code').exists()).toBe(true)
    const backToDoc = wrapper.findAll('.cw-head .cw-btn').find(btn => btn.text().includes('返回表格'))
    expect(backToDoc).toBeTruthy()
    await backToDoc!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cw-docpreview').exists()).toBe(true)
  })

  it('derives a form for the pack manifest JSON', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = await render()
    const manifestRow = wrapper.findAll('.wb-row').find(row => row.text().includes('打包清单'))
    expect(manifestRow).toBeTruthy()
    await manifestRow!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.schema-form').exists()).toBe(true)
    expect(
      wrapper.findAll('input').some(input => (input.element as HTMLInputElement).value === 'portable'),
    ).toBe(true)
  })

  it('shows the lifecycle strip', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = await render()
    const life = wrapper.find('.wb-life')
    expect(life.exists()).toBe(true)
    expect(life.text()).toContain('写作')
    expect(life.text()).toContain('结构')
    expect(life.text()).toContain('机制')
    expect(life.text()).toContain('资产')
    expect(life.text()).toContain('打包')
    const mech = wrapper.findAll('.wb-life-chip').find(chip => chip.text().includes('机制'))!
    await mech.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('玩法')
    expect(wrapper.text()).toContain('工具')
  })

  it('assets step lists pack assets and opens their forms', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = await render()
    const assetsChip = wrapper.findAll('.wb-life-chip').find(chip => chip.text().includes('资产'))!
    await assetsChip.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('角色 / 地点 / 遭遇 / 物品')
    expect(wrapper.text()).toContain('世界书')
    const asset = wrapper.findAll('.cw-asset').find(btn => btn.text().includes('npcs / guide'))
    expect(asset).toBeTruthy()
    await asset!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.schema-form').exists()).toBe(true)
  })

  it('playtest creates a game directly with the starter character', async () => {
    i18n.global.locale.value = 'zh-CN'
    const playtest = vi.spyOn(creatorApi, 'playtest').mockResolvedValue({
      ok: true,
      game_key: 'web_g1',
      module_id: 'ctest',
      adventure_id: 'a1',
    } as never)
    const wrapper = await render()
    const button = wrapper.findAll('.wb-btn').find(btn => btn.text() === '试玩')
    expect(button).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()
    expect(playtest).toHaveBeenCalledWith('project-ctest123', 3, 'dnd2024_srd', 'zh-CN')
    expect(testRouter!.currentRoute.value.name).toBe('play')
    expect(testRouter!.currentRoute.value.query.game).toBe('web_g1')
  })

  it('playtest falls back to create setup when the rule has no quick preset', async () => {
    i18n.global.locale.value = 'zh-CN'
    vi.spyOn(creatorApi, 'playtest').mockResolvedValue({
      ok: false,
      error_code: 'playtest_unsupported',
      error: 'no preset',
    } as never)
    vi.spyOn(creatorApi, 'install').mockResolvedValue({
      ok: true,
      install: { ok: true, id: 'ctest', enabled: false },
    } as never)
    const setRunning = vi.spyOn(pluginApi, 'setRunning').mockResolvedValue({ ok: true } as never)
    vi.spyOn(moduleApi, 'detail').mockResolvedValue({
      ok: true,
      module: { adventures: [{ adventure_id: 'a1' }] },
    } as never)
    const wrapper = await render()
    const button = wrapper.findAll('.wb-btn').find(btn => btn.text() === '试玩')
    await button!.trigger('click')
    await flushPromises()
    expect(setRunning).toHaveBeenCalledWith('ctest', true)
    expect(testRouter!.currentRoute.value.name).toBe('create')
    expect(testRouter!.currentRoute.value.query.module_id).toBe('ctest')
    expect(testRouter!.currentRoute.value.query.adventure_id).toBe('a1')
    expect(testRouter!.currentRoute.value.query.return_to).toBe('studio')
    expect(testRouter!.currentRoute.value.query.studio).toBe('project-ctest123')
  })

  it('collapses the AI rail to an edge button', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = await render()
    expect(wrapper.find('.wb-ai-edge').exists()).toBe(false)
    wrapper.findComponent(CreatorAssistantPanel).vm.$emit('close')
    await flushPromises()
    expect(wrapper.find('.wb-ai-edge').exists()).toBe(true)
  })
})