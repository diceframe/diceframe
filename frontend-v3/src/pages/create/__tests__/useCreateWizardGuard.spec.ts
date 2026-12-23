/* eslint-disable vue/one-component-per-file */
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, nextTick, ref } from 'vue'
import { beforeEach, describe, expect, it } from 'vitest'
import { useCreateWizardDraftGuard, type CreateWizardDraftGuard } from '../useCreateWizardGuard'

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
