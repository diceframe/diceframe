import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import CreatorPackageExportDialog from '../CreatorPackageExportDialog.vue'

const exportPluginPackage = vi.fn()
const downloadBlob = vi.fn()

vi.mock('@/lib/i18n', () => ({
  LOCALE_OPTIONS: [{ value: 'zh-CN', label: '简体中文' }],
  useAppLocale: () => ({ locale: ref('zh-CN'), t: (key: string) => key }),
}))

vi.mock('@/api/endpoints', () => ({
  catalogApi: {
    worlds: vi.fn(async () => ({ worlds: [{ id: 'w1', name: '测试世界' }] })),
    rules: vi.fn(async () => ({ rules: [] })),
    adventures: vi.fn(async () => ({ adventures: [] })),
    exportPluginPackage: (...args: unknown[]) => exportPluginPackage(...args),
  },
  lorebookApi: { books: vi.fn(async () => ({ books: [] })) },
  charactersApi: { listCards: vi.fn(async () => ({ cards: [] })) },
}))

vi.mock('@/lib/browser', () => ({ downloadBlob: (...args: unknown[]) => downloadBlob(...args) }))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ success: vi.fn(), error: vi.fn() }),
}))

let wrapper: VueWrapper | null = null

async function mountDialog() {
  wrapper = mount(CreatorPackageExportDialog, {
    props: { open: true },
    attachTo: document.body,
    global: {
      stubs: {
        DfModal: { template: '<div class="modal-stub"><slot /><slot name="footer" /></div>' },
        SubmissionWizard: true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

async function fillBasics(w: VueWrapper) {
  await w.get('#creator-export-id').setValue('my-pack')
  await w.get('#creator-export-name').setValue('我的包')
  await w.get('#creator-export-world').setValue('w1')
}

async function chooseFormat(w: VueWrapper, value: 'package' | 'source') {
  const selects = w.findAll('select')
  const formatSelect = selects.find(s => s.find('option[value="source"]').exists())!
  await formatSelect.setValue(value)
}

async function clickExport(w: VueWrapper) {
  const button = w.findAll('button').find(b => b.text().includes('creatorExportAdventureAction'))!
  await button.trigger('click')
  await flushPromises()
}

beforeEach(() => {
  exportPluginPackage.mockReset()
  exportPluginPackage.mockResolvedValue(new Response(new Blob(['zip-bytes'])))
  downloadBlob.mockReset()
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
  document.body.innerHTML = ''
})

describe('CreatorPackageExportDialog license gate', () => {
  it('blocks source export without an explicit license and sends it once filled', async () => {
    const w = await mountDialog()
    await fillBasics(w)
    await chooseFormat(w, 'source')

    expect(w.find('#creator-export-license').exists()).toBe(true)
    await clickExport(w)
    expect(exportPluginPackage).not.toHaveBeenCalled()
    expect(w.text()).toContain('creatorExportLicenseRequired')

    await w.get('#creator-export-license').setValue('  CC-BY-4.0  ')
    await clickExport(w)

    expect(exportPluginPackage).toHaveBeenCalledTimes(1)
    expect(exportPluginPackage.mock.calls[0]?.[0]).toMatchObject({ flat: true, license: 'CC-BY-4.0' })
    expect(downloadBlob).toHaveBeenCalledTimes(1)
  })

  it('does not require a license for regular package export', async () => {
    const w = await mountDialog()
    await fillBasics(w)
    await chooseFormat(w, 'package')

    expect(w.find('#creator-export-license').exists()).toBe(false)
    await clickExport(w)

    expect(exportPluginPackage).toHaveBeenCalledTimes(1)
    expect(exportPluginPackage.mock.calls[0]?.[0]).toMatchObject({ flat: false, license: '' })
  })

  it('omits residual license when switching from source back to package format', async () => {
    const w = await mountDialog()
    await fillBasics(w)
    await chooseFormat(w, 'source')
    await w.get('#creator-export-license').setValue('CC-BY-4.0')
    await chooseFormat(w, 'package')

    expect(w.find('#creator-export-license').exists()).toBe(false)
    await clickExport(w)

    expect(exportPluginPackage).toHaveBeenCalledTimes(1)
    expect(exportPluginPackage.mock.calls[0]?.[0]).toMatchObject({ flat: false, license: '' })
  })
})
