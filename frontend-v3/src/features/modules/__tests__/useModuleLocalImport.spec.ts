import { effectScope } from 'vue'
import { expect, it, vi } from 'vitest'
import { useModuleLocalImport } from '../useModuleLocalImport'

const previewImport = vi.hoisted(() => vi.fn())
vi.mock('../api', () => ({ modulesFeatureApi: { previewImport } }))
vi.mock('@/lib/i18n', () => ({ useAppLocale: () => ({ t: (key: string) => key }) }))
vi.mock('@/stores/useToastStore', () => ({ useToastStore: () => ({ error: vi.fn() }) }))

it('keeps the latest file and its blockers when an earlier preview finishes last', async () => {
  let finish!: (result: { blockers: string[] }) => void
  previewImport.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    .mockResolvedValueOnce({ blockers: ['blocked'] })
  const scope = effectScope()
  const api = scope.run(() => useModuleLocalImport({ onImported: vi.fn() }))!
  try {
    const first = api.onPickPackage(new File([], 'A.zip'))
    const second = new File([], 'B.zip')
    await api.onPickPackage(second)
    finish({ blockers: [] })
    await first
    expect(api.importFile.value).toBe(second)
    expect(api.importPreview.value?.blockers).toEqual(['blocked'])
    expect(api.importBusy.value).toBe(false)
    expect(api.canCommitImport.value).toBe(false)
    previewImport.mockResolvedValueOnce({ blockers: [] })
    await api.onPickPackage(new File([], 'C.zip'))
    expect(api.canCommitImport.value).toBe(true)
  } finally {
    scope.stop()
  }
})
