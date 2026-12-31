import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import { useGuidedTour } from '@/components/guide/useGuidedTour'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import InfraHandoffSection from '../InfraHandoffSection.vue'

enableAutoUnmount(afterEach)

const apiMocks = vi.hoisted(() => ({
  catalog: vi.fn(),
  shareQr: vi.fn(),
  receiveQr: vi.fn(),
  qrStatus: vi.fn(),
  exportPackage: vi.fn(),
  importPackage: vi.fn(),
  listPeers: vi.fn(),
  pairPeer: vi.fn(),
  deletePeer: vi.fn(),
  comparePeer: vi.fn(),
  pullPeer: vi.fn(),
  pushPeer: vi.fn(),
  getWebdavConfig: vi.fn(),
  saveWebdavConfig: vi.fn(),
  compareWebdav: vi.fn(),
  pushWebdav: vi.fn(),
  pullWebdav: vi.fn(),
  exportFullBackup: vi.fn(),
  inspectFullBackup: vi.fn(),
  restoreFullBackup: vi.fn(),
}))

const nativeScan = vi.hoisted(() => vi.fn())
vi.mock('@/lib/androidHostBridge', async importOriginal => ({
  ...await importOriginal<typeof import('@/lib/androidHostBridge')>(),
  getAndroidHostTransport: () => 'message',
  callAndroidHost: nativeScan,
}))

const systemMocks = vi.hoisted(() => ({
  restart: vi.fn(async () => ({ ok: true })),
}))

const browserMocks = vi.hoisted(() => ({
  downloadResponse: vi.fn(async () => 'hs-1.dfhandoff.zip'),
}))

vi.mock('@/api/endpoints', () => ({
  handoffApi: apiMocks,
  systemApi: systemMocks,
}))

vi.mock('@/lib/browser', () => ({
  downloadResponse: browserMocks.downloadResponse,
}))

function resetDefaultMocks() {
  apiMocks.catalog.mockResolvedValue({
    ok: true,
    schema_version: 1,
    qr_transfer: true,
    server_instance_id: 'srv-local',
    install_id: 'inst-1',
    games: [
      {
        sync_id: 'hs-1',
        game_key: 'g1',
        world_name: 'Arkham Noir',
        rule_name: 'Call of Cthulhu',
        round_number: 7,
        state_sha256: 'abc',
        memory_count: 14,
      },
    ],
  })
  apiMocks.exportPackage.mockResolvedValue(new Response(new Uint8Array([80, 75, 3, 4])))
  apiMocks.importPackage.mockResolvedValue({ ok: true, round_number: 8, memories_restored: 16 })
  apiMocks.listPeers.mockResolvedValue({ ok: true, peers: [] })
  apiMocks.getWebdavConfig.mockResolvedValue({
    ok: true,
    webdav: {
      enabled: false,
      url: '',
      username: '',
      remote_dir: 'diceframe-handoff',
      encrypted: true,
      password_configured: false,
      passphrase_configured: false,
    },
  })
  apiMocks.saveWebdavConfig.mockImplementation(async (payload) => ({
    ok: true,
    webdav: {
      enabled: payload.enabled,
      url: payload.url,
      username: payload.username,
      remote_dir: payload.remote_dir,
      encrypted: payload.encrypted,
      password_configured: Boolean(payload.password),
      passphrase_configured: Boolean(payload.passphrase),
    },
  }))
  apiMocks.compareWebdav.mockResolvedValue({ ok: true, mode: 'webdav', items: [] })
  apiMocks.exportFullBackup.mockResolvedValue(new Response(new Uint8Array([80, 75, 3, 4])))
  apiMocks.inspectFullBackup.mockResolvedValue({
    ok: true,
    needs_passphrase: false,
    backup: {
      schema_version: 1,
      app_version: '5.0.8',
      created_at: '2026-12-28T05:00:00Z',
      include_secrets: false,
      encrypted: false,
      file_count: 6,
      total_bytes: 20480,
      categories: { saves: 3, databases: 2, plugins: 1 },
    },
  })
  apiMocks.restoreFullBackup.mockResolvedValue({
    ok: true,
    restored_files: 6,
    restored_secrets: false,
    pre_restore_backup: 'pre_restore_20261228.dfbackup.zip',
    restart_required: true,
  })
}

describe('InfraHandoffSection', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    i18n.global.locale.value = 'en'
    setActivePinia(createPinia())
    resetDefaultMocks()
  })

  it('scans an Android save without importing until confirmed, keeping a copy on divergence', async () => {
    const pinia = createPinia()
    const toastSuccess = vi.spyOn(useToastStore(pinia), 'success')
    const file = new File(['save'], 'save.dfhandoff.zip')
    nativeScan.mockResolvedValueOnce({ ok: true, data: { raw: 'DFQR2:game:http:192.168.1.10:18000:fixture' } })
    apiMocks.receiveQr.mockResolvedValueOnce({
      file, preview: { world_name: 'Incoming save', round_number: 12, memory_count: 4 },
    })
    apiMocks.importPackage.mockRejectedValueOnce(new ApiError('Conflict', 409, 'HANDOFF_CONFLICT'))
    const wrapper = mount(InfraHandoffSection, { global: { plugins: [pinia, i18n] } })
    await flushPromises()
    await wrapper.findAll('button').find(b => b.text() === 'Scan to receive save')!.trigger('click')
    await flushPromises()
    expect(nativeScan).toHaveBeenCalledWith('scanQrCode', expect.anything(), expect.anything())
    expect(apiMocks.receiveQr).toHaveBeenCalledWith('game', 'DFQR2:game:http:192.168.1.10:18000:fixture', expect.anything())
    expect(toastSuccess).toHaveBeenCalled()
    expect(wrapper.text()).toContain('Incoming save')
    expect(apiMocks.importPackage).not.toHaveBeenCalled()
    const submit = wrapper.findAll('button').find(b => b.text() === 'Import now')!
    await submit.trigger('click')
    await flushPromises()
    expect(apiMocks.importPackage).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('Progress has diverged')
    await submit.trigger('click')
    await flushPromises()
    expect(apiMocks.importPackage).toHaveBeenLastCalledWith(file, 'copy')
  })

  it('surfaces QR receive failures with a toast alert instead of silently resetting', async () => {
    const pinia = createPinia()
    const toastError = vi.spyOn(useToastStore(pinia), 'error')
    nativeScan.mockResolvedValueOnce({ ok: true, data: { raw: 'DFQR2:game:http:192.168.1.10:18000:fixture' } })
    apiMocks.receiveQr.mockRejectedValueOnce(new ApiError('Could not fetch the file.', 410, 'HANDOFF_QR_UNREACHABLE'))
    const wrapper = mount(InfraHandoffSection, { global: { plugins: [pinia, i18n] } })
    await flushPromises()
    await wrapper.findAll('button').find(b => b.text() === 'Scan to receive save')!.trigger('click')
    await flushPromises()
    expect(toastError).toHaveBeenCalledWith('Could not fetch the file.')
  })

  it('only inspects a scanned whole-device backup and respects cancellation', async () => {
    const pinia = createPinia()
    const confirm = vi.spyOn(useToastStore(pinia), 'confirm').mockResolvedValue(false)
    const file = new File(['backup'], 'test.dfbackup.zip')
    nativeScan.mockResolvedValueOnce({ ok: true, data: { raw: 'DFQR1:backup:fixture' } })
    apiMocks.receiveQr.mockResolvedValueOnce({ file, preview: null })
    const wrapper = mount(InfraHandoffSection, { global: { plugins: [pinia, i18n] } })
    await flushPromises()
    await wrapper.findAll('[role="tab"]').find(tab => tab.text().includes('Full Backup'))!.trigger('click')
    await wrapper.findAll('button').find(b => b.text() === 'Scan to receive backup')!.trigger('click')
    await flushPromises()
    expect(apiMocks.inspectFullBackup).toHaveBeenCalledWith(file, '')
    expect(apiMocks.restoreFullBackup).not.toHaveBeenCalled()
    await wrapper.findAll('button').find(b => b.text() === 'Restore to this device')!.trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ danger: true }))
    expect(apiMocks.restoreFullBackup).not.toHaveBeenCalled()
  })

  it('hides QR actions on older servers without the transfer capability', async () => {
    apiMocks.catalog.mockResolvedValueOnce({ games: [] })
    const wrapper = mount(InfraHandoffSection, { global: { plugins: [createPinia(), i18n] } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('Scan to receive')
    expect(wrapper.findComponent({ name: 'DfFilePicker' }).exists()).toBe(true)
  })

  it('exports a local campaign handoff package through downloadResponse', async () => {
    const wrapper = mount(InfraHandoffSection, {
      global: { plugins: [createPinia(), i18n] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('Arkham Noir')
    const exportBtn = wrapper.findAll('button').find(b => b.text().includes('Export package'))
    expect(exportBtn).toBeDefined()
    await exportBtn!.trigger('click')
    await flushPromises()

    expect(apiMocks.exportPackage).toHaveBeenCalledWith('hs-1')
    expect(browserMocks.downloadResponse).toHaveBeenCalledTimes(1)
  })

  it('retries offline package import with overwrite after user confirms a 409 conflict', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const toast = useToastStore()
    vi.spyOn(toast, 'confirm').mockResolvedValue(true)

    apiMocks.importPackage
      .mockRejectedValueOnce(new ApiError('Conflict', 409, 'HANDOFF_CONFLICT'))
      .mockResolvedValueOnce({ ok: true, round_number: 9, memories_restored: 20 })

    const wrapper = mount(InfraHandoffSection, {
      global: { plugins: [pinia, i18n] },
    })
    await flushPromises()

    const file = new File([new Uint8Array([80, 75, 3, 4])], 'hs-1.dfhandoff.zip', { type: 'application/zip' })
    const picker = wrapper.findComponent({ name: 'DfFilePicker' })
    picker.vm.$emit('update:file', file)
    await flushPromises()

    const importBtn = wrapper.findAll('button').find(b => b.text().includes('Import now'))
    expect(importBtn).toBeDefined()
    await importBtn!.trigger('click')
    await flushPromises()

    expect(toast.confirm).toHaveBeenCalledTimes(1)
    expect(apiMocks.importPackage).toHaveBeenNthCalledWith(1, file, 'fast_forward')
    expect(apiMocks.importPackage).toHaveBeenNthCalledWith(2, file, 'overwrite')
  })

  it('preserves unsaved WebDAV drafts and dirty state when switching tabs', async () => {
    const wrapper = mount(InfraHandoffSection, {
      global: { plugins: [createPinia(), i18n] },
    })
    await flushPromises()

    const webdavTab = wrapper.findAll('[role="tab"]').find(el => el.text().includes('WebDAV'))
    expect(webdavTab).toBeDefined()
    await webdavTab!.trigger('click')
    await flushPromises()

    const urlInput = wrapper.find('input[placeholder*="dav.example.com"]')
    await urlInput.setValue('https://dav.example.com/dav/')
    await flushPromises()
    expect((wrapper.vm as unknown as { isDirty: boolean }).isDirty).toBe(true)

    const filesTab = wrapper.findAll('[role="tab"]').find(el => el.text().includes('Offline Package'))
    await filesTab!.trigger('click')
    await flushPromises()

    expect((wrapper.vm as unknown as { isDirty: boolean }).isDirty).toBe(true)
    expect((urlInput.element as HTMLInputElement).value).toBe('https://dav.example.com/dav/')
  })

  it('shows a clean warning without spamming peer/WebDAV requests when connected to a legacy server (404)', async () => {
    apiMocks.catalog.mockRejectedValueOnce(new ApiError('Not Found', 404))
    const wrapper = mount(InfraHandoffSection, {
      global: { plugins: [createPinia(), i18n] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('not supported by this server')
    expect(apiMocks.listPeers).not.toHaveBeenCalled()
    expect(apiMocks.getWebdavConfig).not.toHaveBeenCalled()
    expect(useGuidedTour().hasCurrentGuide.value).toBe(false)
    expect(useGuidedTour().startCurrent()).toBe(false)
  })

  it('waits for the peer request and leaves the guide unavailable when it returns 404', async () => {
    let rejectPeers!: (error: ApiError) => void
    apiMocks.listPeers.mockReturnValueOnce(new Promise((_resolve, reject) => { rejectPeers = reject }))
    const wrapper = mount(InfraHandoffSection, {
      global: { plugins: [createPinia(), i18n] },
    })
    await flushPromises()

    expect(apiMocks.listPeers).toHaveBeenCalledOnce()
    const guideWasAvailableDuringProbe = useGuidedTour().hasCurrentGuide.value
    rejectPeers(new ApiError('Not Found', 404))
    await flushPromises()

    expect(guideWasAvailableDuringProbe).toBe(false)
    expect(wrapper.text()).toContain('not supported by this server')
    expect(useGuidedTour().startCurrent()).toBe(false)
  })

  it('stops an active guide when a peer reload removes its targets', async () => {
    const wrapper = mount(InfraHandoffSection, {
      global: { plugins: [createPinia(), i18n] },
    })
    await flushPromises()
    const tour = useGuidedTour()
    expect(tour.startCurrent()).toBe(true)

    apiMocks.listPeers.mockRejectedValueOnce(new ApiError('Not Found', 404))
    wrapper.getComponent({ name: 'HandoffPeersPanel' }).vm.$emit('reloadPeers')
    await flushPromises()

    expect(wrapper.find('[data-guide-target="handoff-tabs"]').exists()).toBe(false)
    expect(tour.active.value).toBe(false)
    expect(tour.hasCurrentGuide.value).toBe(false)
  })

  it.each(['zh-CN', 'en', 'ja', 'de', 'ru'] as const)('names the WebDAV encryption switch in %s', (locale) => {
    expect(i18n.global.te('handoffGuideWebdavBody', locale)).toBe(true)
    expect(i18n.global.te('handoffWebdavEncryptToggle', locale)).toBe(true)
    const body = i18n.global.t('handoffGuideWebdavBody', {}, { locale })
    const toggle = i18n.global.t('handoffWebdavEncryptToggle', {}, { locale })
    expect(body).toContain(toggle)
  })

  it('keeps the unified-channel explainer in the page guide instead of a persistent info banner', async () => {
    const wrapper = mount(InfraHandoffSection, {
      global: { plugins: [createPinia(), i18n] },
    })
    await flushPromises()

    expect(wrapper.text()).not.toContain('One handoff format')
    expect(wrapper.find('[data-guide-target="handoff-tabs"]').exists()).toBe(true)

    const tour = useGuidedTour()
    expect(tour.currentGuideId.value).toBe('settings-handoff')
    expect(tour.hasCurrentGuide.value).toBe(true)
    expect(tour.startCurrent()).toBe(true)
    expect(tour.active.value).toBe(true)
    expect(tour.activeSteps.value.map(step => step.id)).toEqual(['tabs', 'panel', 'help'])
    expect(tour.activeSteps.value[1].target).toBe('[data-guide-target="handoff-panel-files"]')
  })

  it('exports full backup and inspects/restores an uploaded backup archive in the unified Backup tab', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const toast = useToastStore()
    vi.spyOn(toast, 'confirm').mockResolvedValue(true)

    const wrapper = mount(InfraHandoffSection, {
      global: { plugins: [pinia, i18n] },
    })
    await flushPromises()

    const backupTab = wrapper.findAll('[role="tab"]').find(el => el.text().includes('Full Backup'))
    expect(backupTab).toBeDefined()
    await backupTab!.trigger('click')
    await flushPromises()

    const exportBtn = wrapper.findAll('button').find(b => b.text().includes('Export full backup'))
    expect(exportBtn).toBeDefined()
    await exportBtn!.trigger('click')
    await flushPromises()
    expect(apiMocks.exportFullBackup).toHaveBeenCalledWith({ include_secrets: false, passphrase: undefined })

    const file = new File([new Uint8Array([80, 75, 3, 4])], 'DiceFrame-backup.dfbackup.zip', { type: 'application/zip' })
    const backupPanel = wrapper.findComponent({ name: 'HandoffBackupPanel' })
    const picker = backupPanel.findComponent({ name: 'DfFilePicker' })
    picker.vm.$emit('update:file', file)
    await flushPromises()

    expect(apiMocks.inspectFullBackup).toHaveBeenCalledWith(file, '')
    expect(wrapper.text()).toContain('6 files')

    const restoreBtn = wrapper.findAll('button').find(b => b.text().includes('Restore to this device'))
    expect(restoreBtn).toBeDefined()
    await restoreBtn!.trigger('click')
    await flushPromises()

    expect(apiMocks.restoreFullBackup).toHaveBeenCalledWith(file, { passphrase: undefined, restore_secrets: false })
    expect(wrapper.text()).toContain('Restart DiceFrame now')
  })
})
