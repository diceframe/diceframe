/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { computed, defineComponent, h, reactive } from 'vue'
import { RouterView, createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import SettingsPage from '../SettingsPage.vue'
import { useGlobalPageRefresh } from '@/composables'

const mocks = vi.hoisted(() => ({
  storeLoad: vi.fn(async () => {}),
}))

const paneState = reactive({
  dirty: false,
  discard: vi.fn(),
  save: vi.fn(async () => true),
})

vi.mock('@/stores/useSettingsStore', () => ({
  useSettingsStore: () => ({
    loaded: true,
    loading: false,
    error: '',
    config: {},
    savedConfig: {},
    load: mocks.storeLoad,
  }),
}))
vi.mock('@/stores/useUpdateStore', () => ({
  useUpdateStore: () => ({ hasAnyUpdate: false }),
}))

const PaneStub = defineComponent({
  name: 'PaneStub',
  setup(_, { expose }) {
    expose({
      isDirty: computed(() => paneState.dirty),
      saving: computed(() => false),
      save: paneState.save,
      discard: () => {
        paneState.dirty = false
        paneState.discard()
      },
    })
    return () => h('div', { class: 'pane-stub' })
  },
})

const OtherPage = defineComponent({
  name: 'OtherPage',
  setup: () => () => h('div', 'other-page'),
})

async function mountSettings() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/settings', component: SettingsPage },
      { path: '/other', component: OtherPage },
    ],
  })
  const wrapper = mount(RouterView, {
    global: {
      plugins: [pinia, router, i18n],
      stubs: {
        ProvidersPane: PaneStub,
        ModelsPane: PaneStub,
        ExternalAiPane: PaneStub,
        ExperiencePanes: PaneStub,
        InfraPanes: PaneStub,
      },
    },
  })
  await router.push('/settings')
  await router.isReady()
  await flushPromises()
  return { wrapper, router, toast: useToastStore() }
}

describe('SettingsPage unsaved guard', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    setActivePinia(createPinia())
    paneState.dirty = false
    paneState.discard.mockClear()
    mocks.storeLoad.mockClear()
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('confirms once before route leave and runs pane discard only on confirm', async () => {
    const { wrapper, router, toast } = await mountSettings()
    paneState.dirty = true

    const blocked = router.push('/other')
    await flushPromises()
    expect(toast.confirmReq?.title).toBe(i18n.global.t('unsavedLeaveTitle'))
    expect(toast.confirmReq?.content).toBe(i18n.global.t('settingsUnsavedLeaveDesc'))
    expect(toast.confirmReq?.confirmText).toBe(i18n.global.t('settingsDiscardAndLeave'))
    expect(toast.confirmReq?.cancelText).toBe(i18n.global.t('settingsKeepEditing'))
    expect(router.currentRoute.value.path).toBe('/settings')

    toast.settleConfirm(false)
    await blocked
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/settings')
    expect(paneState.discard).not.toHaveBeenCalled()

    const allowed = router.push('/other')
    await flushPromises()
    toast.settleConfirm(true)
    await allowed
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/other')
    expect(paneState.discard).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('prompts only once when switching sections discards dirty pane edits', async () => {
    const { wrapper, router, toast } = await mountSettings()
    paneState.dirty = true

    const modelsButton = wrapper.findAll('button')
      .find(btn => btn.text().includes(i18n.global.t('settingsSectionModels')))
    expect(modelsButton).toBeTruthy()
    await modelsButton!.trigger('click')
    await flushPromises()

    expect(toast.confirmReq?.title).toBe(i18n.global.t('unsavedLeaveTitle'))
    toast.settleConfirm(true)
    await flushPromises()

    expect(paneState.discard).toHaveBeenCalledTimes(1)
    expect(toast.confirmReq).toBeNull()
    expect(router.currentRoute.value.query.section).toBe('models')
    wrapper.unmount()
  })

  it('confirms before refreshing settings via the unified header refresh when the pane is dirty', async () => {
    const { wrapper, toast } = await mountSettings()
    paneState.dirty = true

    const { triggerRefresh } = useGlobalPageRefresh()
    const pendingRefresh = triggerRefresh()
    await flushPromises()
    expect(toast.confirmReq?.title).toBe(i18n.global.t('unsavedLeaveTitle'))
    expect(mocks.storeLoad).not.toHaveBeenCalled()

    toast.settleConfirm(true)
    await pendingRefresh
    await flushPromises()
    expect(paneState.discard).toHaveBeenCalledTimes(1)
    expect(mocks.storeLoad).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
})
