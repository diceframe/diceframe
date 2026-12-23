/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, ref } from 'vue'
import { RouterView, createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { useUnsavedGuard, type UseUnsavedGuardReturn } from '../useUnsavedGuard'

describe('useUnsavedGuard', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    setActivePinia(createPinia())
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('blocks route leave until discard is confirmed, then runs discard and navigates', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const dirty = ref(true)
    const discard = vi.fn()
    const Harness = defineComponent({
      setup() {
        useUnsavedGuard({ isDirty: dirty, discard })
        return () => h('div', 'harness')
      },
    })
    const Other = defineComponent({ setup: () => () => h('div', 'other') })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', component: Harness },
        { path: '/other', component: Other },
      ],
    })
    const wrapper = mount(RouterView, { global: { plugins: [pinia, router] } })
    await router.push('/')
    await router.isReady()
    await flushPromises()
    expect(wrapper.text()).toContain('harness')

    const toast = useToastStore()
    const blocked = router.push('/other')
    await flushPromises()
    expect(toast.confirmReq?.title).toBe(i18n.global.t('unsavedChangesTitle'))
    expect(router.currentRoute.value.path).toBe('/')
    toast.settleConfirm(false)
    await blocked
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/')
    expect(discard).not.toHaveBeenCalled()

    const allowed = router.push('/other')
    await flushPromises()
    toast.settleConfirm(true)
    await allowed
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/other')
    expect(discard).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('offers save in the shared choice prompt and does not discard when save succeeds', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const dirty = ref(true)
    const save = vi.fn(async () => {
      dirty.value = false
      return true
    })
    const discard = vi.fn()
    let api!: UseUnsavedGuardReturn
    const Harness = defineComponent({
      setup() {
        api = useUnsavedGuard({ isDirty: dirty, save, discard })
        return () => h('div')
      },
    })
    const wrapper = mount(Harness, { global: { plugins: [pinia] } })
    const toast = useToastStore()
    const pending = api.confirmLeave({ reason: 'custom', title: 'plugin.json' })
    await flushPromises()
    expect(toast.choiceReq?.title).toBe('plugin.json')
    expect(toast.choiceReq?.confirmText).toBe(i18n.global.t('saveAction'))
    expect(toast.choiceReq?.secondaryText).toBe(i18n.global.t('settingsDiscardChanges'))
    toast.settleChoice('confirm')
    expect(await pending).toBe(true)
    expect(save).toHaveBeenCalledTimes(1)
    expect(discard).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('cancels when save fails or the user cancels', async () => {
    const dirty = ref(true)
    const save = vi.fn(async () => false)
    const discard = vi.fn()
    let api!: UseUnsavedGuardReturn
    const Harness = defineComponent({
      setup() {
        api = useUnsavedGuard({
          isDirty: dirty,
          save,
          discard,
          confirm: (prompt) => (prompt.canSave ? 'save' : 'cancel'),
        })
        return () => h('div')
      },
    })
    const wrapper = mount(Harness)
    expect(await api.confirmLeave()).toBe(false)
    expect(save).toHaveBeenCalledTimes(1)
    expect(discard).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('hides Save in the prompt when canSave returns false', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const dirty = ref(true)
    const saving = ref(false)
    const save = vi.fn(async () => true)
    const discard = vi.fn()
    let api!: UseUnsavedGuardReturn
    const Harness = defineComponent({
      setup() {
        api = useUnsavedGuard({ isDirty: dirty, save, canSave: () => !saving.value, discard })
        return () => h('div')
      },
    })
    const wrapper = mount(Harness, { global: { plugins: [pinia] } })
    const toast = useToastStore()

    saving.value = true
    const pending = api.confirmLeave({ reason: 'custom', title: 'plugin.json' })
    await flushPromises()
    expect(toast.choiceReq).toBeNull()
    expect(toast.confirmReq?.title).toBe('plugin.json')
    expect(toast.confirmReq?.confirmText).toBe(i18n.global.t('leaveWithoutSaving'))
    expect(toast.confirmReq?.cancelText).toBe(i18n.global.t('settingsKeepEditing'))
    toast.settleConfirm(true)
    expect(await pending).toBe(true)
    expect(save).not.toHaveBeenCalled()
    expect(discard).toHaveBeenCalledTimes(1)

    saving.value = false
    const offered = api.confirmLeave({ reason: 'custom', title: 'plugin.json' })
    await flushPromises()
    expect(toast.choiceReq?.confirmText).toBe(i18n.global.t('saveAction'))
    toast.settleChoice('cancel')
    expect(await offered).toBe(false)
    wrapper.unmount()
  })

  it('refuses a custom save choice while canSave is false', async () => {
    const dirty = ref(true)
    const save = vi.fn(async () => true)
    const discard = vi.fn()
    let api!: UseUnsavedGuardReturn
    const Harness = defineComponent({
      setup() {
        api = useUnsavedGuard({
          isDirty: dirty,
          save,
          discard,
          canSave: () => false,
          confirm: () => 'save',
        })
        return () => h('div')
      },
    })
    const wrapper = mount(Harness)
    expect(await api.confirmLeave()).toBe(false)
    expect(save).not.toHaveBeenCalled()
    expect(discard).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('lets clean or bypassed state leave without prompting', async () => {
    const dirty = ref(false)
    const bypass = ref(false)
    const confirm = vi.fn(() => 'cancel' as const)
    let api!: UseUnsavedGuardReturn
    const Harness = defineComponent({
      setup() {
        api = useUnsavedGuard({ isDirty: dirty, bypass, confirm, routeLeave: false, beforeUnload: false })
        return () => h('div')
      },
    })
    const wrapper = mount(Harness)
    expect(await api.confirmLeave()).toBe(true)
    expect(confirm).not.toHaveBeenCalled()
    dirty.value = true
    expect(api.isGuardActive.value).toBe(true)
    bypass.value = true
    expect(api.isGuardActive.value).toBe(false)
    expect(await api.confirmLeave()).toBe(true)
    expect(confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('arms beforeunload only while dirty and not bypassed', () => {
    const dirty = ref(true)
    const bypass = ref(false)
    const Harness = defineComponent({
      setup() {
        useUnsavedGuard({ isDirty: dirty, bypass, beforeUnload: true, routeLeave: false })
        return () => h('div')
      },
    })
    const wrapper = mount(Harness)
    const dirtyEvent = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(dirtyEvent)
    expect(dirtyEvent.defaultPrevented).toBe(true)

    bypass.value = true
    const bypassedEvent = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(bypassedEvent)
    expect(bypassedEvent.defaultPrevented).toBe(false)
    wrapper.unmount()
  })
})
