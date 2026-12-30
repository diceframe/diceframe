import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter, type RouteRecordRaw } from 'vue-router'
import { defineComponent, nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '@/App.vue'

vi.mock('@/router', () => ({
  isGuestPlayRoute: () => false,
  isPublicRoute: () => false,
}))

vi.mock('@/api/client', () => ({
  api: {},
  checkOwnerAccess: vi.fn().mockResolvedValue('allowed'),
}))

vi.mock('@/peer/store/peerSession', () => ({
  usePeerSessionStore: () => ({
    peekPersistedSession: () => null,
    restoreHostOnStartup: vi.fn(),
  }),
}))

const StubPage = defineComponent({
  name: 'PlayPage',
  template: '<div class="stub-page">page</div>',
})

const routes: RouteRecordRaw[] = [
  { path: '/play', name: 'play', component: StubPage, meta: { noShell: true } },
  { path: '/town', name: 'town-lobby', component: StubPage, meta: { noShell: true } },
  { path: '/town/play/:saveId', name: 'town-play', component: StubPage, meta: { noShell: true } },
  { path: '/overview', name: 'overview', component: StubPage },
]

describe('App shellless fullscreen wrappers', () => {
  beforeEach(() => {
    localStorage.setItem('diceframe_locale_chosen_v1', '1')
  })

  afterEach(() => {
    localStorage.clear()
  })

  async function mountAt(path: string) {
    const router = createRouter({ history: createMemoryHistory(), routes })
    await router.push(path)
    await router.isReady()
    const wrapper = mount(App, {
      global: {
        plugins: [router],
        stubs: {
          FirstLaunchLanguageGate: true,
          UpdateReadinessBanner: true,
          GuestSessionBanner: true,
          HostPeerBanner: true,
          AppShell: { template: '<div class="app-shell"><slot /></div>' },
          UpdateApplyConfirmModal: true,
          DfToastHost: true,
        },
      },
    })
    await nextTick()
    return wrapper
  }

  it.each([
    ['/play', 'play'],
    ['/town', 'town-lobby'],
    ['/town/play/save-1', 'town-play'],
  ])('gives %s (%s) a definite viewport-height wrapper chain', async (path) => {
    const wrapper = await mountAt(path)
    const outer = wrapper.findAll('div')[0]
    expect(outer.classes()).toContain('h-[100dvh]')
    expect(outer.classes()).toContain('flex')
    const inner = outer.find('div.flex-1.min-h-0.flex.flex-col.overflow-hidden')
    expect(inner.exists()).toBe(true)
    wrapper.unmount()
  })

  it('keeps non-fullscreen shellless routes without forced viewport height', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/login', name: 'login', component: StubPage, meta: { noShell: true } }],
    })
    await router.push('/login')
    await router.isReady()
    const wrapper = mount(App, {
      global: {
        plugins: [router],
        stubs: {
          FirstLaunchLanguageGate: true,
          UpdateReadinessBanner: true,
          GuestSessionBanner: true,
          HostPeerBanner: true,
          UpdateApplyConfirmModal: true,
          DfToastHost: true,
        },
      },
    })
    await nextTick()
    const outer = wrapper.findAll('div')[0]
    expect(outer.classes()).not.toContain('h-[100dvh]')
    wrapper.unmount()
  })
})
