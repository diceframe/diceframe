import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { i18n } from '../src/i18n'
import ManuscriptWorkspace from '../src/features/creator/manuscript/ManuscriptWorkspace.vue'
import { changedHunks, diffLines, summarize } from '../src/features/creator/manuscript/diff'
import { manuscriptPaths, parseSections } from '../src/features/creator/manuscript/structure'

const STORY = `# 夜雾之城

## 第一章 码头夜谈

### 1.1 线人

雨在铁皮棚上砸出闷响。

GM: 察觉检定。
`

describe('manuscript diff', () => {
  it('marks identical text as unchanged', () => {
    const lines = diffLines('a\nb', 'a\nb')
    expect(lines.every(line => line.kind === 'same')).toBe(true)
    expect(summarize(lines)).toEqual({ added: 0, removed: 0 })
  })

  it('reports insertions, deletions and replacements', () => {
    const added = diffLines('a\nc', 'a\nb\nc')
    expect(summarize(added)).toEqual({ added: 1, removed: 0 })
    expect(added.filter(line => line.kind === 'add').map(line => line.text)).toEqual(['b'])

    const removed = diffLines('a\nb\nc', 'a\nc')
    expect(summarize(removed)).toEqual({ added: 0, removed: 1 })

    const replaced = diffLines('a\nold\nc', 'a\nnew\nc')
    expect(summarize(replaced)).toEqual({ added: 1, removed: 1 })
  })

  it('keeps line numbers aligned for review', () => {
    const lines = diffLines('one\ntwo\nthree', 'one\nTWO\nthree')
    const added = lines.find(line => line.kind === 'add')
    const deleted = lines.find(line => line.kind === 'del')
    expect(added?.newLine).toBe(2)
    expect(deleted?.oldLine).toBe(2)
  })

  it('collapses unchanged runs around changes', () => {
    const before = Array.from({ length: 20 }, (_, index) => `line ${index}`).join('\n')
    const after = before.replace('line 10', 'line ten')
    const hunks = changedHunks(diffLines(before, after))
    expect(hunks.length).toBeLessThan(10)
    expect(hunks.some(line => line.kind === 'add' && line.text === 'line ten')).toBe(true)
    expect(hunks.some(line => line.text === 'line 10')).toBe(true)
  })
})

describe('manuscript structure', () => {
  it('derives chapters and scenes from headings', () => {
    const sections = parseSections(STORY).filter(section => section.level > 0)
    expect(sections.map(section => [section.level, section.title])).toEqual([
      [1, '夜雾之城'], [2, '第一章 码头夜谈'], [3, '1.1 线人'],
    ])
  })

  it('keeps prose before the first heading', () => {
    const sections = parseSections('前言\n## 章\n正文')
    expect(sections[0]).toMatchObject({ level: 0, start: 0, end: 0 })
  })

  it('lists only manuscript Markdown files in reading order', () => {
    expect(manuscriptPaths({
      'manuscript/10-b.md': '',
      'manuscript/2-a.md': '',
      'manuscript/notes.txt': '',
      'content/npc.json': '',
    })).toEqual(['manuscript/2-a.md', 'manuscript/10-b.md'])
  })
})

describe('ManuscriptWorkspace', () => {
  const files = { 'manuscript/01-harbor.md': STORY }

  function mountWorkspace() {
    return mount(ManuscriptWorkspace, {
      props: { files, revision: 3 },
      global: { plugins: [i18n] },
    })
  }

  it('shows the tree, headings and prose', () => {
    const wrapper = mountWorkspace()
    expect(wrapper.text()).toContain('01-harbor')
    expect(wrapper.text()).toContain('第一章 码头夜谈')
    expect(wrapper.text()).toContain('雨在铁皮棚上砸出闷响。')
  })

  it('renders an agent diff for the changed file', () => {
    const before = '## 一章\n旧句子'
    const after = '## 一章\n新句子'
    const lines = diffLines(before, after)
    const wrapper = mount(ManuscriptWorkspace, {
      props: { files: { 'manuscript/01-harbor.md': after }, revision: 4,
        diffs: { 'manuscript/01-harbor.md': { path: 'manuscript/01-harbor.md', lines, ...summarize(lines) } } },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('新句子')
    expect(wrapper.text()).toContain('旧句子')
  })

  it('lists every changed file and switches the diff on click', async () => {
    const filesMap = { 'manuscript/01-a.md': '甲\n新甲\n', 'manuscript/02-b.md': '乙\n新乙\n' }
    const first = diffLines('甲\n旧甲\n', filesMap['manuscript/01-a.md'])
    const second = diffLines('乙\n旧乙\n', filesMap['manuscript/02-b.md'])
    const wrapper = mount(ManuscriptWorkspace, {
      props: { files: filesMap, revision: 4, diffs: {
        'manuscript/01-a.md': { path: 'manuscript/01-a.md', lines: first, ...summarize(first) },
        'manuscript/02-b.md': { path: 'manuscript/02-b.md', lines: second, ...summarize(second) },
      } },
      global: { plugins: [i18n] },
    })
    const changes = wrapper.findAll('.ms-change')
    expect(changes).toHaveLength(2)
    await changes[1]!.trigger('click')
    expect(wrapper.text()).toContain('旧乙')
  })

  it('offers undo for the latest run and emits it', async () => {
    const wrapper = mount(ManuscriptWorkspace, {
      props: { files, revision: 5, undoTo: 3 },
      global: { plugins: [i18n] },
    })
    const undo = wrapper.findAll('.ms-action').find(button => button.classes('undo'))
    expect(undo).toBeTruthy()
    await undo!.trigger('click')
    expect(wrapper.emitted('undo')).toHaveLength(1)
  })

  it('hides undo when there is nothing to revert', () => {
    const wrapper = mountWorkspace()
    expect(wrapper.find('.ms-action.undo').exists()).toBe(false)
  })

  it('shows a live preview beside the editor', async () => {
    const wrapper = mountWorkspace()
    await wrapper.find('.ms-action').trigger('click')
    await wrapper.find('textarea').setValue('## 新章\n正文一')
    const preview = wrapper.find('[data-testid="manuscript-preview"]')
    expect(preview.exists()).toBe(true)
    expect(preview.html()).toContain('新章')
  })

  it('shows story bible references from the compile report', () => {
    const wrapper = mount(ManuscriptWorkspace, {
      props: { files, revision: 3, references: [
        { path: 'manuscript/01-harbor.md', kind: 'npc', id: 'mara' },
        { path: 'manuscript/01-harbor.md', kind: 'map_location', id: 'harbor' },
        { path: 'manuscript/01-harbor.md', kind: 'npc', id: 'mara' },
      ] },
      global: { plugins: [i18n] },
    })
    expect(wrapper.text()).toContain('mara')
    expect(wrapper.text()).toContain('harbor')
    expect(wrapper.text()).toContain('Characters')
  })

  it('saves edited text for the selected file', async () => {
    const wrapper = mountWorkspace()
    await wrapper.find('.ms-action').trigger('click')
    const editor = wrapper.find('textarea')
    expect(editor.exists()).toBe(true)
    await editor.setValue('## 新的一章\n新的正文')
    const save = wrapper.findAll('.ms-action').find(button => button.classes('primary'))
    await save!.trigger('click')
    expect(wrapper.emitted('save')).toEqual([['manuscript/01-harbor.md', '## 新的一章\n新的正文']])
  })
})