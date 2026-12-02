import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { i18n } from '../src/i18n'
import { extractAgentFileChange } from '@/features/creator/agentFileEvents'
import ManuscriptWorkspace from '@/features/creator/manuscript/ManuscriptWorkspace.vue'
import CenterViews from '@/features/creator/workbench/CenterViews.vue'

describe('extractAgentFileChange', () => {
  it('recognizes creator_project_update, manuscript tools, and compile receipts', () => {
    expect(extractAgentFileChange({
      event: 'tool_result',
      payload: {
        tool: 'creator_project_update',
        ok: true,
        result: { ok: true, changed: ['plugin.json', 'content/rules/base.json'], revision: 3 },
      },
    })).toEqual({
      tool: 'creator_project_update',
      paths: ['plugin.json', 'content/rules/base.json'],
      revision: 3,
    })

    expect(extractAgentFileChange({
      event: 'tool_result',
      payload: {
        tool: 'creator_manuscript_patch',
        ok: true,
        result: { ok: true, path: 'manuscript/01-opening.md', revision: 4 },
      },
    })).toEqual({
      tool: 'creator_manuscript_patch',
      paths: ['manuscript/01-opening.md'],
      revision: 4,
    })

    expect(extractAgentFileChange({
      event: 'tool_result',
      payload: {
        tool: 'creator_manuscript_create',
        ok: true,
        result: { ok: true, path: 'manuscript/02-harbor.md', revision: 5 },
      },
    })).toEqual({
      tool: 'creator_manuscript_create',
      paths: ['manuscript/02-harbor.md'],
      revision: 5,
    })

    expect(extractAgentFileChange({
      event: 'tool_result',
      payload: {
        tool: 'creator_manuscript_patch',
        ok: false,
        result: { ok: false, error: 'conflict' },
      },
    })).toBeNull()
  })
})

describe('ManuscriptWorkspace external update guard', () => {
  it('prompts before overwriting dirty editor draft and refreshes preview on confirm', async () => {
    const wrapper = mount(ManuscriptWorkspace, {
      global: { plugins: [i18n] },
      props: {
        files: { 'manuscript/01.md': '# 第一幕\n初始正文' },
        revision: 1,
        hideTree: true,
        activePath: 'manuscript/01.md',
      },
    })

    await wrapper.find('button.ms-action').trigger('click')
    const editor = wrapper.find('textarea.ms-editor')
    await editor.setValue('# 第一幕\n用户手写草稿')

    // Agent updates the same manuscript in the background.
    await wrapper.setProps({
      files: { 'manuscript/01.md': '# 第一幕\nAI 助手新写的版本' },
      revision: 2,
    })

    // User draft is preserved and an explicit prompt asks whether to refresh editor & preview.
    expect((wrapper.find('textarea.ms-editor').element as HTMLTextAreaElement).value).toBe('# 第一幕\n用户手写草稿')
    expect(wrapper.find('[data-testid="manuscript-external-update"]').exists()).toBe(true)

    // Clicking reload updates both editor draft and live markdown preview.
    await wrapper.find('[data-testid="manuscript-reload-latest"]').trigger('click')
    expect((wrapper.find('textarea.ms-editor').element as HTMLTextAreaElement).value).toBe('# 第一幕\nAI 助手新写的版本')
    expect(wrapper.find('[data-testid="manuscript-preview"]').text()).toContain('AI 助手新写的版本')
    expect(wrapper.find('[data-testid="manuscript-external-update"]').exists()).toBe(false)
  })
})

describe('CenterViews external update sync and guard', () => {
  it('auto-syncs clean source view on revision update and prompts when dirty', async () => {
    const wrapper = mount(CenterViews, {
      props: {
        files: { 'content/rules/base.json': '{"dice_system":"d20"}' },
        kind: 'rule',
        zh: true,
        view: 'source',
        path: 'content/rules/base.json',
        revision: 1,
      },
    })

    // In read-only preview mode, external update refreshes immediately without banner.
    await wrapper.setProps({
      files: { 'content/rules/base.json': '{"dice_system":"2d6"}' },
      revision: 2,
    })
    expect(wrapper.text()).toContain('2d6')
    expect(wrapper.find('[data-testid="center-external-update"]').exists()).toBe(false)

    // Enter advanced source edit mode and make an unsaved change.
    const editBtn = wrapper.findAll('button').find(btn => btn.text().includes('高级编辑') || btn.text().includes('Advanced'))
    expect(editBtn).toBeTruthy()
    await editBtn!.trigger('click')
    const textarea = wrapper.find('textarea.cw-codeedit')
    await textarea.setValue('{"dice_system":"d100"}')

    // External update while dirty must NOT silently overwrite user edits.
    await wrapper.setProps({
      files: { 'content/rules/base.json': '{"dice_system":"3d6"}' },
      revision: 3,
    })
    expect((wrapper.find('textarea.cw-codeedit').element as HTMLTextAreaElement).value).toBe('{"dice_system":"d100"}')
    expect(wrapper.find('[data-testid="center-external-update"]').exists()).toBe(true)

    // Confirming refresh loads the latest version.
    await wrapper.find('[data-testid="center-reload-latest"]').trigger('click')
    expect((wrapper.find('textarea.cw-codeedit').element as HTMLTextAreaElement).value).toBe('{"dice_system":"3d6"}')
    expect(wrapper.find('[data-testid="center-external-update"]').exists()).toBe(false)
  })
})
