import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { handoffApi } from '@/api/endpoints'
import HandoffQrDialog from '../HandoffQrDialog.vue'

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

it('shows an opt-in local repair after ten seconds and keeps the QR on cancellation', async () => {
  vi.useFakeTimers()
  vi.spyOn(handoffApi, 'shareQr').mockResolvedValue({
    id: 'offer', ttl: 300, size: 5, host: '192.168.1.3', port: 18000,
    addresses: ['192.168.1.3'], code: 'test', firewall_command: 'review-me',
  })
  vi.spyOn(handoffApi, 'qrStatus').mockResolvedValue({ state: 'waiting' })
  const repair = vi.spyOn(handoffApi, 'repairQrFirewall').mockResolvedValue({ repaired: false })
  const wrapper = mount(HandoffQrDialog, {
    props: { kind: 'game' },
    global: {
      plugins: [createPinia(), i18n],
      stubs: { DfModal: { template: '<div><slot /></div>' }, DfQrCode: true },
    },
  })
  try {
    wrapper.vm.send({ kind: 'game', sync_id: 'one' }, 'Adventure')
    await flushPromises()
    expect(wrapper.text()).not.toContain('review-me')
    await vi.advanceTimersByTimeAsync(11000)
    expect(wrapper.text()).toContain('review-me')
    expect(repair).not.toHaveBeenCalled()
    await wrapper.get('[data-testid="qr-firewall"]').trigger('click')
    await flushPromises()
    expect(repair).toHaveBeenCalledWith('offer')
    expect(wrapper.text()).toContain(i18n.global.t('handoffQrRepairSkipped'))
    expect(wrapper.find('df-qr-code-stub').exists()).toBe(true)
  } finally {
    wrapper.unmount()
  }
})
