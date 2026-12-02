import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import CreatorStudioView from '../src/features/creator/CreatorStudioView.vue'
import { creatorApi } from '../src/api/creator'

const sampleProject = {
  id: 'project-pr3',
  name: '测试工坊',
  revision: 2,
  digest: 'sha256:pr3',
  undo: { to_revision: 1 },
  files: {
    'plugin.json': JSON.stringify({
      schema_version: 1,
      id: 'sample-pr3',
      name: '测试工坊',
      version: '0.1.0',
      plugin_type: 'content-pack',
    }),
    'manuscript/01-intro.md': '# 测试工坊\n\n## 第一幕\n\n正文。\n',
  },
}

describe('PR-3 Creator Studio layout, splitters, and diagnostic quick-fix', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
    vi.spyOn(creatorApi, 'read').mockResolvedValue({ ok: true, project: sampleProject as never })
    vi.spyOn(creatorApi, 'compile').mockResolvedValue({ ok: true, references: [] } as never)
  })

  async function mountStudio() {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/creator', name: 'creator', component: { template: '<div />' } },
        { path: '/creator/studio/:projectId', name: 'creator-studio', component: { template: '<div />' } },
      ],
    })
    await router.push('/creator/studio/project-pr3')
    const wrapper = mount(CreatorStudioView, {
      global: { plugins: [i18n, router], stubs: { CreatorAssistantPanel: true, SubmissionWizard: true } },
    })
    await flushPromises()
    return wrapper
  }

  it('places the lifecycle rail inside wb-body and provides draggable splitters with double-click reset', async () => {
    localStorage.setItem('df.creator.navWidth', '300')
    localStorage.setItem('df.creator.aiWidth', '420')
    const wrapper = await mountStudio()

    expect(wrapper.find('.wb-body > .wb-life').exists()).toBe(true)
    expect(wrapper.find('[data-testid="wb-splitter-nav"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="wb-splitter-ai"]').exists()).toBe(true)
    expect((wrapper.get('.wb-nav').element as HTMLElement).style.width).toBe('300px')
    expect((wrapper.get('.wb-ai').element as HTMLElement).style.width).toBe('420px')

    await wrapper.get('[data-testid="wb-splitter-nav"]').trigger('dblclick')
    expect((wrapper.get('.wb-nav').element as HTMLElement).style.width).toBe('232px')
    expect(localStorage.getItem('df.creator.navWidth')).toBe('232')

    await wrapper.get('[data-testid="wb-splitter-ai"]').trigger('dblclick')
    expect((wrapper.get('.wb-ai').element as HTMLElement).style.width).toBe('360px')
    expect(localStorage.getItem('df.creator.aiWidth')).toBe('360')
  })

  it('offers one-click fix for missing config.schema.json and re-validates cleanly', async () => {
    const validateSpy = vi.spyOn(creatorApi, 'validate')
      .mockResolvedValueOnce({
        ok: true,
        installable: false,
        package_check: { ok: false, errors: ['插件包缺少配置声明文件：config.schema.json'] },
        diagnostics: [{
          code: 'plugin_config_schema_missing',
          message: '插件包缺少配置声明文件：config.schema.json',
          fix_action: 'create_empty_config_schema',
          target_path: 'config.schema.json',
        }],
      } as never)
      .mockResolvedValueOnce({
        ok: true,
        installable: true,
        package_check: { ok: true, errors: [] },
        diagnostics: [],
      } as never)

    const updateSpy = vi.spyOn(creatorApi, 'update').mockResolvedValue({
      ok: true,
      project: {
        ...sampleProject,
        revision: 3,
        files: {
          ...sampleProject.files,
          'config.schema.json': '{\n  "type": "object",\n  "properties": {}\n}\n',
        },
      } as never,
    })

    const wrapper = await mountStudio()
    const packChip = wrapper.findAll('.wb-life-chip').find(c => c.text().includes('打包'))!
    await packChip.trigger('click')
    await flushPromises()

    const fixBtn = wrapper.get('[data-testid="wb-fix-config-schema"]')
    expect(fixBtn.text()).toContain('config.schema.json')
    expect(wrapper.find('[data-testid="wb-send-errors-ai"]').exists()).toBe(true)

    await fixBtn.trigger('click')
    await flushPromises()

    expect(updateSpy).toHaveBeenCalledWith('project-pr3', expect.objectContaining({
      expected_revision: 2,
      files: { 'config.schema.json': '{\n  "type": "object",\n  "properties": {}\n}\n' },
    }))
    expect(validateSpy).toHaveBeenCalledTimes(2)
  })
})
