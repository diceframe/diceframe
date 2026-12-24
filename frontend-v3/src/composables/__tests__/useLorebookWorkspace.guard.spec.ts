/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h } from 'vue'
import { RouterView, createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { useLorebookWorkspace } from '@/composables/useLorebookWorkspace'
import { useToastStore } from '@/stores/useToastStore'

const mocks = vi.hoisted(() => ({
  worlds: vi.fn(async () => ({ worlds: [{ id: 'w1', name: 'World One' }] })),
  books: vi.fn(async () => ({ books: [{ id: 'b1', name: 'Book One', enabled: true }] })),
  entries: vi.fn(async () => ({ entries: [] })),
  characters: vi.fn(async () => ({ players: [] })),
  gamesLoad: vi.fn(async () => {}),
  createEntry: vi.fn(async () => ({ ok: true })),
}))

vi.mock('@/api/modules/lorebook', () => ({
  lorebookApi: {
    worlds: mocks.worlds,
    books: mocks.books,
    entries: mocks.entries,
    updateEntry: vi.fn(),
    createEntry: mocks.createEntry,
    deleteEntry: vi.fn(),
    moveEntry: vi.fn(),
  },
}))
vi.mock('@/api/modules/games', () => ({
  gamesApi: { characters: mocks.characters },
}))
vi.mock('@/stores/useGamesStore', () => ({
  useGamesStore: () => ({ games: [], activeGame: null, load: mocks.gamesLoad }),
}))

type Workspace = ReturnType<typeof useLorebookWorkspace>

const OtherPage = defineComponent({ name: 'OtherPage', setup: () => () => h('div', 'other') })

async function mountWorkspace(path = '/lorebook') {
  const pinia = createPinia()
  setActivePinia(pinia)
  let workspace!: Workspace
  const Harness = defineComponent({
    name: 'LorebookHarness',
    setup() {
      workspace = useLorebookWorkspace()
      return () => h('div', 'lorebook')
    },
  })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/lorebook', component: Harness },
      { path: '/other', component: OtherPage },
    ],
  })
  const wrapper = mount(RouterView, { global: { plugins: [pinia, router] } })
  await router.push(path)
  await router.isReady()
  await flushPromises()
  await flushPromises()
  return { wrapper, router, workspace, toast: useToastStore() }
}

describe('useLorebookWorkspace unsaved guard', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    setActivePinia(createPinia())
    mocks.worlds.mockClear()
    mocks.books.mockClear()
    mocks.entries.mockClear()
    mocks.gamesLoad.mockClear()
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  async function makeDirty(workspace: Workspace) {
    await workspace.startNew()
    workspace.editing.value = { ...(workspace.editing.value || {}), name: 'Edited entry' }
    expect(workspace.entryDirty.value).toBe(true)
  }

  it('blocks route leave while dirty, discards on confirm, and arms beforeunload', async () => {
    const { wrapper, router, workspace, toast } = await mountWorkspace()
    await makeDirty(workspace)

    const unloadEvent = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(unloadEvent)
    expect(unloadEvent.defaultPrevented).toBe(true)

    const blocked = router.push('/other')
    await flushPromises()
    expect(toast.confirmReq?.title).toBe(i18n.global.t('loreUnsavedTitle'))
    expect(toast.confirmReq?.content).toBe(i18n.global.t('loreUnsavedConfirm'))
    expect(router.currentRoute.value.path).toBe('/lorebook')

    toast.settleConfirm(false)
    await blocked
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/lorebook')
    expect(workspace.entryDirty.value).toBe(true)

    const allowed = router.push('/other')
    await flushPromises()
    toast.settleConfirm(true)
    await allowed
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/other')
    expect(workspace.editing.value).toBeNull()
    expect(workspace.entryDirty.value).toBe(false)

    wrapper.unmount()
    const cleanEvent = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(cleanEvent)
    expect(cleanEvent.defaultPrevented).toBe(false)
  })

  it('guards query-world updates only', async () => {
    const { wrapper, router, workspace, toast } = await mountWorkspace()
    await makeDirty(workspace)

    await router.push({ path: '/lorebook', query: { tab: 'entries' } })
    await flushPromises()
    expect(toast.confirmReq).toBeNull()

    const worldChange = router.push({ path: '/lorebook', query: { world: 'w2' } })
    await flushPromises()
    expect(toast.confirmReq?.title).toBe(i18n.global.t('loreUnsavedTitle'))
    toast.settleConfirm(false)
    await worldChange
    await flushPromises()
    expect(router.currentRoute.value.query.world).toBeUndefined()

    const worldAllowed = router.push({ path: '/lorebook', query: { world: 'w2' } })
    await flushPromises()
    toast.settleConfirm(true)
    await worldAllowed
    await flushPromises()
    expect(router.currentRoute.value.query.world).toBe('w2')
    wrapper.unmount()
  })
  it('guards a content-language switch with an unsaved draft and never writes it to another book', async () => {
    const { workspace, toast } = await mountWorkspace()
    await makeDirty(workspace)
    const originalBook = workspace.selectedBookId.value
    workspace.contentLang.value = 'zh'
    await flushPromises()
    expect(toast.confirmReq?.title).toBe(i18n.global.t('loreUnsavedTitle'))
    toast.settleConfirm(false)
    await flushPromises()
    expect(workspace.contentLang.value).toBe('en')
    expect(workspace.editing.value).not.toBeNull()
    expect(workspace.selectedBookId.value).toBe(originalBook)

    // Even if the selection changes behind the editor's back, saving must not
    // create the draft in a different book.
    workspace.selectedBookId.value = 'book-zh'
    await workspace.saveEntry()
    expect(mocks.createEntry).not.toHaveBeenCalled()
    expect(workspace.editing.value).not.toBeNull()
  })
})
