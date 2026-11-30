import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import CreatorStudioView from '../src/features/creator/CreatorStudioView.vue'
import CreatorAssistantPanel from '../src/features/creator/CreatorAssistantPanel.vue'
import { creatorApi } from '../src/api/creator'

const manuscriptProject = {
  id: 'project-ctest123', name: '测试冒险', revision: 3, digest: 'sha256:x',
  undo: { to_revision: 2 },
  files: {
    'plugin.json': JSON.stringify({ id: 'ctest', name: '测试冒险', version: '0.1.0', kind: 'adventure', plugin_type: 'content-pack' }),
    'manuscript/01-opening.md': '# 测试冒险\n\n## 第一幕\n\n### 场景 1\n\n正文。\n',
    'content/npcs/guide.json': '{"kind":"npc","id":"guide","name":"向导"}',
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
      ],
    })
    await router.push('/creator/studio/project-ctest123')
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
    const sourceRow = wrapper.findAll('.wb-row').find(row => row.text().includes('guide'))
    expect(sourceRow).toBeTruthy()
    await sourceRow!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.cw-code').exists()).toBe(true)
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