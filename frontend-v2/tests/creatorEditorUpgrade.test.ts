import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import ManuscriptWorkspace from '../src/features/creator/manuscript/ManuscriptWorkspace.vue'
import CodeSourceEditor from '../src/features/creator/workbench/CodeSourceEditor.vue'
import CreatorStudioView from '../src/features/creator/CreatorStudioView.vue'
import { creatorApi } from '../src/api/creator'

const mocks = vi.hoisted(() => ({ prompt: vi.fn() }))
vi.mock('../src/composables/usePrompt', () => ({
  usePrompt: () => ({ prompt: mocks.prompt }),
}))

describe('PR-4 Creator manual editor upgrade', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    mocks.prompt.mockReset().mockResolvedValue(null)
    i18n.global.locale.value = 'zh-CN'
  })

  it('supports 3-mode toggle, DSL quick-insert, outline bar, dirty indicator, and Ctrl+S in ManuscriptWorkspace', async () => {
    const wrapper = mount(ManuscriptWorkspace, {
      props: {
        files: {
          'manuscript/01-start.md': '# 序幕\n\n## 第一章\n\n### 酒馆\n\n雨夜。\n',
        },
        revision: 1,
        hideTree: true,
        activePath: 'manuscript/01-start.md',
      },
      global: { plugins: [i18n] },
    })

    // Outline bar renders chapter and scene headings
    expect(wrapper.get('[data-testid="ms-outline"]').text()).toContain('第一章')
    expect(wrapper.get('[data-testid="ms-outline"]').text()).toContain('酒馆')

    // Switch to Write-only mode
    const writeBtn = wrapper.findAll('[data-testid="ms-mode-toggle"] button').find(b => b.text() === '写作')!
    await writeBtn.trigger('click')
    expect(wrapper.find('.ms-editor-split.is-write-only').exists()).toBe(true)
    expect(wrapper.find('[data-testid="manuscript-preview"]').exists()).toBe(false)

    // Switch to Split mode and insert DSL snippet
    const splitBtn = wrapper.findAll('[data-testid="ms-mode-toggle"] button').find(b => b.text() === '分屏')!
    await splitBtn.trigger('click')
    expect(wrapper.find('[data-testid="manuscript-preview"]').exists()).toBe(true)
    await wrapper.get('[data-dsl="npc"]').trigger('click')
    expect(wrapper.find('[data-testid="ms-dirty-dot"]').exists()).toBe(true)

    // Ctrl+S triggers save without leaving edit mode
    await wrapper.get('textarea.ms-editor').trigger('keydown', { key: 's', ctrlKey: true })
    const saved = wrapper.emitted('save')
    expect(saved).toBeTruthy()
    expect(saved![0][0]).toBe('manuscript/01-start.md')
    expect(String(saved![0][1])).toContain('@npc:')
    expect(wrapper.find('textarea.ms-editor').exists()).toBe(true)
  })

  it('provides line numbers, live JSON syntax diagnostics, one-click format, and Ctrl+S in CodeSourceEditor', async () => {
    const wrapper = mount(CodeSourceEditor, {
      props: {
        modelValue: '{"a":1,"b":2}',
        path: 'content/npcs/innkeeper.json',
        zh: true,
        label: 'Source editor',
      },
    })

    expect(wrapper.findAll('.code-line-no')).toHaveLength(1)
    expect(wrapper.get('[data-testid="code-json-status"]').classes()).toContain('is-ok')

    await wrapper.get('[data-testid="code-format-json"]').trigger('click')
    const formatted = wrapper.emitted('update:modelValue')
    expect(formatted).toBeTruthy()
    expect(String(formatted![0][0])).toContain('\n  "a": 1,')

    // Invalid JSON shows diagnostic error and disables format button
    await wrapper.setProps({ modelValue: '{\n  "a": \n}' })
    expect(wrapper.findAll('.code-line-no')).toHaveLength(3)
    expect(wrapper.get('[data-testid="code-json-status"]').classes()).toContain('is-error')
    expect(wrapper.get('[data-testid="code-format-json"]').attributes('disabled')).toBeDefined()

    // Ctrl+S emits save
    await wrapper.get('textarea.cw-codeedit').trigger('keydown', { key: 's', ctrlKey: true })
    expect(wrapper.emitted('save')).toBeTruthy()

    // Shift+Tab unindents leading spaces instead of inserting spaces
    await wrapper.setProps({ modelValue: '  "a": 1' })
    const ta = wrapper.get('textarea.cw-codeedit').element as HTMLTextAreaElement
    ta.selectionStart = 2
    ta.selectionEnd = 2
    await wrapper.get('textarea.cw-codeedit').trigger('keydown', { key: 'Tab', shiftKey: true })
    const unindented = wrapper.emitted('update:modelValue')!
    expect(unindented[unindented.length - 1][0]).toBe('"a": 1')
  })

  it('keeps draft in edit mode when save fails and localizes DSL snippets for English', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(ManuscriptWorkspace, {
      props: {
        files: { 'manuscript/01-start.md': '# Opening\n' },
        revision: 1,
        busy: false,
        hideTree: true,
        activePath: 'manuscript/01-start.md',
      },
      global: { plugins: [i18n] },
    })
    const splitBtn = wrapper.findAll('[data-testid="ms-mode-toggle"] button').find(b => b.text() === 'Split')!
    await splitBtn.trigger('click')
    await wrapper.get('[data-dsl="chapter"]').trigger('click')
    const edited = (wrapper.get('textarea.ms-editor').element as HTMLTextAreaElement).value
    expect(edited).toContain('## New Chapter')
    expect(edited).not.toContain('新章节')

    // Click Save -> simulate busy true -> false without files updating (save error)
    const saveBtn = wrapper.findAll('button.ms-action.primary')[0]
    await saveBtn.trigger('click')
    await wrapper.setProps({ busy: true })
    await wrapper.setProps({ busy: false })
    // Still in edit mode with user's draft intact
    expect(wrapper.find('textarea.ms-editor').exists()).toBe(true)
    expect((wrapper.get('textarea.ms-editor').element as HTMLTextAreaElement).value).toBe(edited)
  })

  it('supports quick-create manuscript, quick-create asset, and file rename from the directory tree', async () => {
    const baseProject = {
      id: 'project-ed1',
      name: '编辑测试',
      revision: 1,
      digest: 'sha256:ed1',
      files: {
        'plugin.json': JSON.stringify({ id: 'ed1', name: '编辑测试', version: '0.1.0', plugin_type: 'content-pack' }),
        'manuscript/01-intro.md': '# 序章\n',
        'content/npcs/guide.json': '{"kind":"npc","id":"guide","name":"向导"}',
      },
    }
    vi.spyOn(creatorApi, 'read').mockResolvedValue({ ok: true, project: baseProject as never })
    vi.spyOn(creatorApi, 'compile').mockResolvedValue({ ok: true, references: [] } as never)
    const updateSpy = vi.spyOn(creatorApi, 'update').mockImplementation(async (_id, body) => ({
      ok: true,
      project: {
        ...baseProject,
        revision: baseProject.revision + 1,
        files: {
          ...baseProject.files,
          ...(body.files || {}),
        },
      } as never,
    }))

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/creator', name: 'creator', component: { template: '<div />' } },
        { path: '/creator/studio/:projectId', name: 'creator-studio', component: { template: '<div />' } },
      ],
    })
    await router.push('/creator/studio/project-ed1')
    const wrapper = mount(CreatorStudioView, {
      global: { plugins: [i18n, router], stubs: { CreatorAssistantPanel: true, SubmissionWizard: true } },
    })
    await flushPromises()

    // Create new manuscript
    mocks.prompt.mockResolvedValueOnce('第二章')
    await wrapper.get('[data-testid="wb-new-manuscript"]').trigger('click')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith('project-ed1', expect.objectContaining({
      files: expect.objectContaining({}),
    }))
    const createdPath = Object.keys(updateSpy.mock.calls[0][1].files || {})[0]
    expect(createdPath).toMatch(/^manuscript\/02-.*\.md$/)

    // Create new NPC via asset menu
    mocks.prompt.mockResolvedValueOnce('blacksmith')
    await wrapper.get('[data-testid="wb-new-asset-toggle"]').trigger('click')
    await wrapper.get('[data-create="npc"]').trigger('click')
    await flushPromises()
    expect(Object.keys(updateSpy.mock.calls[1][1].files || {})[0]).toBe('content/npcs/blacksmith.json')

    // Duplicate NPC name must not overwrite existing file
    mocks.prompt.mockResolvedValueOnce('guide')
    await wrapper.get('[data-testid="wb-new-asset-toggle"]').trigger('click')
    await wrapper.get('[data-create="npc"]').trigger('click')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.wb-error').text()).toContain('content/npcs/guide.json')

    // Rename file via tree row button
    mocks.prompt.mockResolvedValueOnce('content/npcs/elder.json')
    const renameButtons = wrapper.findAll('[data-testid="wb-rename-file"]')
    expect(renameButtons.length).toBeGreaterThan(0)
    await renameButtons[renameButtons.length - 1].trigger('click')
    await flushPromises()
    const renameCall = updateSpy.mock.calls[2][1]
    expect(Object.keys(renameCall.files || {})[0]).toBe('content/npcs/elder.json')
    expect(renameCall.remove?.length).toBe(1)
  })
})
