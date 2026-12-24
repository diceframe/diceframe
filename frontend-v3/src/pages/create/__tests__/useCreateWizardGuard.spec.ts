/* eslint-disable vue/one-component-per-file */
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, nextTick, ref } from 'vue'
import { beforeEach, describe, expect, it } from 'vitest'
import { useCreateWizardDraftGuard, type CreateWizardDraftField, type CreateWizardDraftGuard } from '../useCreateWizardGuard'

describe('useCreateWizardDraftGuard', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.removeItem('df_v3_create_wizard_draft_v2')
  })

  it('captures the baseline once ready, flags edits, and bypasses after launch', async () => {
    const state = ref('a')
    const ready = ref(false)
    let api!: CreateWizardDraftGuard
    const Harness = defineComponent({
      setup() {
        api = useCreateWizardDraftGuard(() => state.value, ready)
        return () => h('div')
      },
    })
    const wrapper = mount(Harness)
    expect(api.isDirty.value).toBe(false)
    ready.value = true
    await nextTick()
    await nextTick()
    expect(api.isDirty.value).toBe(false)

    state.value = 'b'
    expect(api.isDirty.value).toBe(true)

    api.allowLeave()
    expect(api.isDirty.value).toBe(false)
    expect(api.guard.isGuardActive.value).toBe(false)
    wrapper.unmount()
  })
})

describe('useCreateWizardDraftGuard auto-fill isolation', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.removeItem('df_v3_create_wizard_draft_v2')
  })

  function setup(initial: unknown[]) {
    const refs = initial.map(value => ref(value))
    const fields: CreateWizardDraftField[] = refs.map(target => ({
      read: () => target.value,
      write: (value: unknown) => { target.value = value },
    }))
    const ready = ref(false)
    let api!: CreateWizardDraftGuard
    const Harness = defineComponent({
      setup() {
        api = useCreateWizardDraftGuard(
          () => JSON.stringify(refs.map(target => target.value)),
          ready,
          fields,
        )
        return () => h('div')
      },
    })
    return { refs, ready, api: () => api, wrapper: mount(Harness) }
  }

  it('never absorbs edits typed while an adventure request is pending', async () => {
    const { refs, api, wrapper } = setup(['', ''])
    const pending = api().autoFill(async () => {
      refs[0]!.value = 'default'
      await nextTick()
    })
    refs[1]!.value = 'typed during request'
    await pending
    expect(api().isDirty.value).toBe(true)
    refs[1]!.value = ''
    expect(api().isDirty.value).toBe(false)
    wrapper.unmount()
  })

  it('keeps untouched auto-filled defaults clean', async () => {
    const { refs, ready, api, wrapper } = setup(['', 'default'])
    await nextTick()
    api().autoFill(() => { refs[0]!.value = 'auto-default' })
    expect(refs[0]!.value).toBe('auto-default')
    expect(api().isDirty.value).toBe(false)
    ready.value = true
    await nextTick()
    expect(api().isDirty.value).toBe(false)
    wrapper.unmount()
  })

  it('flags a user edit made during the wait and does not let auto-fill overwrite it', async () => {
    const { refs, ready, api, wrapper } = setup(['auto-old', 'user-old'])
    await nextTick()
    // The user edits the second field while the catalog is still loading.
    refs[1]!.value = 'user-typed'
    expect(api().isDirty.value).toBe(true)
    // Auto-fill touches both fields: the untouched one is absorbed, the edited
    // one keeps the user's text.
    api().autoFill(() => {
      refs[0]!.value = 'auto-new'
      refs[1]!.value = 'auto-overwrite'
    })
    expect(refs[0]!.value).toBe('auto-new')
    expect(refs[1]!.value).toBe('user-typed')
    expect(api().isDirty.value).toBe(true)
    ready.value = true
    await nextTick()
    expect(api().isDirty.value).toBe(true)
    wrapper.unmount()
  })

  it('keeps edits through a failed load and its retry', async () => {
    const { refs, ready, api, wrapper } = setup(['', ''])
    await nextTick()
    refs[0]!.value = 'draft-kept'
    // Failed load: nothing auto-fills and the guard stays quiet until ready.
    ready.value = false
    await nextTick()
    // Retry succeeds and auto-fills the other field.
    api().autoFill(() => { refs[1]!.value = 'auto-default' })
    ready.value = true
    await nextTick()
    expect(refs[0]!.value).toBe('draft-kept')
    expect(api().isDirty.value).toBe(true)
    wrapper.unmount()
  })

  it('reports a null write-safe snapshot when auto-fill restores user edits', async () => {
    const { refs, ready, api, wrapper } = setup(['a', 'b'])
    await nextTick()
    ready.value = true
    api().captureBaseline()
    api().autoFill(() => { refs[0]!.value = 'clean-auto' })
    expect(api().isDirty.value).toBe(false)
    refs[1]!.value = 'mine'
    api().autoFill(() => { refs[1]!.value = 'overwrite' })
    expect(refs[1]!.value).toBe('mine')
    expect(api().isDirty.value).toBe(true)
    wrapper.unmount()
  })
})
