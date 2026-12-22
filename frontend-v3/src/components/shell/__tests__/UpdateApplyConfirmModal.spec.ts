import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  updateStatus: vi.fn(),
  updateApply: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  systemApi: {
    updateStatus: mocks.updateStatus,
    updateApply: mocks.updateApply,
  },
}))

import UpdateApplyConfirmModal from '../UpdateApplyConfirmModal.vue'
import { i18n } from '@/lib/i18n'

describe('UpdateApplyConfirmModal', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    document.body.innerHTML = ''
    i18n.global.locale.value = 'zh-CN'
    mocks.updateStatus.mockReset()
    mocks.updateApply.mockReset()
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('pops up globally when a staged update is ready and applies it after confirmation', async () => {
    mocks.updateStatus
      .mockResolvedValueOnce({ state: 'staged', version: '5.0.0', current_version: '4.1.0' })
      .mockResolvedValueOnce({ state: 'applying', version: '5.0.0', current_version: '4.1.0' })
    mocks.updateApply.mockResolvedValue({ ok: true })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(UpdateApplyConfirmModal, {
      global: { plugins: [i18n, pinia] },
      attachTo: document.body,
    })
    await flushPromises()
    await nextTick()
    await nextTick()

    expect(document.body.textContent).toContain(i18n.global.t('updateReadyApplyTitle'))
    expect(document.body.textContent).toContain('5.0.0')
    const confirm = document.body.querySelector('[data-testid="update-apply-confirm"]') as HTMLButtonElement | null
    expect(confirm).not.toBeNull()
    confirm!.click()
    await flushPromises()
    await nextTick()

    expect(mocks.updateApply).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('stays hidden when the staged version is already running', async () => {
    mocks.updateStatus.mockResolvedValue({ state: 'staged', version: '5.0.0', current_version: '5.0.0' })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(UpdateApplyConfirmModal, {
      global: { plugins: [i18n, pinia] },
      attachTo: document.body,
    })
    await flushPromises()
    await nextTick()
    await nextTick()

    expect(document.body.textContent).not.toContain(i18n.global.t('updateReadyApplyTitle'))
    wrapper.unmount()
  })
})
