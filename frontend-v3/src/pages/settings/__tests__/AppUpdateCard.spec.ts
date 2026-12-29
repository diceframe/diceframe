import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import AppUpdateCard from '../AppUpdateCard.vue'
import { resetAndroidHostBridgeForTests } from '@/lib/androidHostBridge'
import { useUpdateStore } from '@/stores/useUpdateStore'

const mocks = vi.hoisted(() => ({
  restart: vi.fn(),
  updateCheck: vi.fn(),
  updateStatus: vi.fn(),
  updateDownload: vi.fn(),
  updateHealth: vi.fn(),
  confirm: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
  toastInfo: vi.fn(),
  toastWarning: vi.fn(),
  routerReplace: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ replace: mocks.routerReplace }),
}))

vi.mock('@/api/endpoints', () => ({
  systemApi: {
    restart: mocks.restart,
    updateCheck: mocks.updateCheck,
    updateStatus: mocks.updateStatus,
    updateDownload: mocks.updateDownload,
    updateHealth: mocks.updateHealth,
    uiBundleCheck: vi.fn().mockResolvedValue({ ok: true, update_available: false }),
    uiBundleStatus: vi.fn().mockResolvedValue({ ok: true }),
  },
}))

vi.mock('@/lib/i18n', () => ({
  useAppLocale: () => ({ locale: { value: 'en' }, t: (key: string) => key }),
}))

vi.mock('@/stores/useSettingsStore', () => ({
  useSettingsStore: () => ({
    config: { update_channel: 'stable', auto_update_enabled: false },
    savePatch: vi.fn().mockResolvedValue(undefined),
  }),
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({
    confirm: mocks.confirm,
    error: mocks.toastError,
    success: mocks.toastSuccess,
    info: mocks.toastInfo,
    warning: mocks.toastWarning,
  }),
}))

const stubs = {
  DfMoreMenu: {
    props: ['items'],
    template: '<div><button v-for="item in items" :key="item.id" :data-testid="`menu-${item.id}`" @click="item.onSelect()">{{ item.label }}</button></div>',
  },
}

describe('AppUpdateCard across browser, legacy APK, and M1 message bridge', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    mocks.updateCheck.mockResolvedValue({
      ok: true,
      update_available: true,
      current_version: '5.0.8',
      latest_version: '5.0.9',
    })
    mocks.updateStatus.mockResolvedValue({
      state: 'idle',
      current_version: '5.0.8',
      self_update: { supported: true, mode: 'portable' },
    })
    mocks.updateDownload.mockResolvedValue({ ok: true })
    mocks.confirm.mockResolvedValue(false)
  })

  afterEach(() => {
    resetAndroidHostBridgeForTests()
    delete window.__DF_ANDROID__
  })

  it('uses desktop confirm and download endpoints in a standard browser', async () => {
    const wrapper = mount(AppUpdateCard, { global: { stubs } })
    const store = useUpdateStore()
    await vi.waitFor(() => expect(store.hasAppUpdate).toBe(true))
    await nextTick()

    await wrapper.find('[data-testid="menu-restart"]').trigger('click')
    expect(mocks.confirm).toHaveBeenCalledTimes(1)
    expect(mocks.restart).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('routes restart through openHostMenu on legacy Android APK bridge', async () => {
    const openHostMenu = vi.fn()
    const checkApkUpdate = vi.fn()
    window.__DF_ANDROID__ = { openHostMenu, checkApkUpdate }

    const wrapper = mount(AppUpdateCard, { global: { stubs } })
    await nextTick()

    await wrapper.find('[data-testid="menu-restart"]').trigger('click')
    await nextTick()
    expect(openHostMenu).toHaveBeenCalledTimes(1)
    expect(mocks.confirm).not.toHaveBeenCalled()
    expect(mocks.restart).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('routes restart through M1 postMessage bridge and shows toast on host error', async () => {
    const listeners = new Set<(ev: { data: string }) => void>()
    const sent: string[] = []
    window.__DF_ANDROID__ = {
      postMessage: vi.fn((raw: string) => {
        const req = JSON.parse(raw) as { id: string; method: string }
        sent.push(req.method)
        const reply = { type: 'response', id: req.id, ok: false, error: 'Host restart blocked' }
        for (const fn of [...listeners]) fn({ data: JSON.stringify(reply) })
      }),
      addEventListener: (_type, fn) => listeners.add(fn),
      removeEventListener: (_type, fn) => listeners.delete(fn),
    }

    const wrapper = mount(AppUpdateCard, { global: { stubs } })
    await nextTick()

    await wrapper.find('[data-testid="menu-restart"]').trigger('click')
    await vi.waitFor(() => expect(mocks.toastError).toHaveBeenCalledWith('Host restart blocked'))
    expect(sent).toEqual(['restartApp'])
    expect(mocks.confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
