import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }))
vi.mock('@/api/client', () => ({ api: (...args: unknown[]) => apiMock(...args) }))

import CenterViews from '@/features/creator/workbench/CenterViews.vue'

describe('asset import', () => {
  it('imports a local lorebook as a lorebook_v3 file', async () => {
    apiMock.mockImplementation(async (path: string) => {
      if (path === '/lorebooks') return { books: [{ id: 'book-1', name: '设定集' }] }
      if (path === '/lorebooks/book-1/export') {
        return { spec: 'lorebook_v3', data: { lorebook: { name: '设定集', entries: [] } } }
      }
      throw new Error(`unexpected ${path}`)
    })
    const wrapper = mount(CenterViews, {
      props: {
        files: { 'plugin.json': '{}' },
        kind: 'adventure',
        zh: true,
        view: 'assets' as const,
        revision: 1,
        busy: false,
      },
    })
    const open = wrapper.findAll('button').find(button => button.text() === '从本机导入')
    expect(open).toBeTruthy()
    await open!.trigger('click')
    await flushPromises()
    const select = wrapper.find('select.cw-input')
    expect(select.exists()).toBe(true)
    await select.setValue('book-1')
    const confirm = wrapper.findAll('button').find(button => button.text() === '导入')
    expect(confirm).toBeTruthy()
    await confirm!.trigger('click')
    await flushPromises()
    const payload = wrapper.emitted('import-files')!.at(-1)![0] as Record<string, string>
    expect(Object.keys(payload)).toEqual(['content/lorebooks/book-1.json'])
    expect(JSON.parse(payload['content/lorebooks/book-1.json']).spec).toBe('lorebook_v3')
  })
})