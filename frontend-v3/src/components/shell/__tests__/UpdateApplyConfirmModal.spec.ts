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
import { useUpdateStore } from '@/stores/useUpdateStore'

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

  it('renders locale-filtered release notes persisted in appStatus even without appCheck', async () => {
    const notes = '# DiceFrame v5.0.8\n\n## 中文\n- 全模式一键安装离线语音\n\n## English\n- Universal one-click offline TTS'
    mocks.updateStatus.mockResolvedValue({
      state: 'staged',
      version: '5.0.8',
      current_version: '5.0.7',
      release_notes: notes,
    })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(UpdateApplyConfirmModal, {
      global: { plugins: [i18n, pinia] },
      attachTo: document.body,
    })
    await flushPromises()
    await nextTick()
    await nextTick()

    const notesEl = document.body.querySelector('[data-testid="update-apply-release-notes"]')
    expect(notesEl).not.toBeNull()
    expect(notesEl!.textContent).toContain('全模式一键安装离线语音')
    expect(notesEl!.textContent).not.toContain('Universal one-click offline TTS')

    i18n.global.locale.value = 'en'
    await nextTick()
    expect(notesEl!.textContent).toContain('Universal one-click offline TTS')
    expect(notesEl!.textContent).not.toContain('全模式一键安装离线语音')
    wrapper.unmount()
  })

  it('falls back to appCheck notes only when latest version matches staged version', async () => {
    mocks.updateStatus.mockResolvedValue({
      state: 'staged',
      version: '5.0.8',
      current_version: '5.0.7',
    })

    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useUpdateStore()
    store.appCheck = {
      ok: true,
      update_available: true,
      current_version: '5.0.7',
      latest: { version: '5.0.9', body: '## 中文\n- 这是 5.0.9 的日志' },
    }

    const wrapper = mount(UpdateApplyConfirmModal, {
      global: { plugins: [i18n, pinia] },
      attachTo: document.body,
    })
    await flushPromises()
    await nextTick()
    await nextTick()

    // Mismatched version (5.0.9 check vs 5.0.8 staged) must not display wrong notes.
    expect(document.body.querySelector('[data-testid="update-apply-release-notes"]')).toBeNull()

    // Once versions align, fallback notes render cleanly.
    store.appCheck = {
      ok: true,
      update_available: true,
      current_version: '5.0.7',
      latest: { version: '5.0.8', body: '## 中文\n- 这是 5.0.8 的日志' },
    }
    await nextTick()
    const notesEl = document.body.querySelector('[data-testid="update-apply-release-notes"]')
    expect(notesEl).not.toBeNull()
    expect(notesEl!.textContent).toContain('这是 5.0.8 的日志')
    wrapper.unmount()
  })
})
