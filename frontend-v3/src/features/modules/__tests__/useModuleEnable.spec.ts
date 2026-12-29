import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/apiError'
import { useModuleEnable } from '../useModuleEnable'

const mocks = vi.hoisted(() => ({ enable: vi.fn(), confirm: vi.fn() }))
vi.mock('../api', () => ({ modulesFeatureApi: { enable: mocks.enable } }))
vi.mock('@/lib/i18n', () => ({
  i18n: { global: { t: (key: string) => key } },
  useAppLocale: () => ({ t: (key: string) => key }),
}))
vi.mock('@/stores/useToastStore', () => ({ useToastStore: () => ({ confirm: mocks.confirm }) }))

describe('useModuleEnable', () => {
  beforeEach(() => vi.resetAllMocks())

  it('enables a regular pack without a second prompt', async () => {
    mocks.enable.mockResolvedValueOnce({ ok: true })
    await expect(useModuleEnable()('demo')).resolves.toBe(true)
    expect(mocks.confirm).not.toHaveBeenCalled()
  })

  it.each([false, true])('respects the sandbox confirmation choice %s', async (confirmed) => {
    mocks.enable
      .mockRejectedValueOnce(new ApiError('Confirmation required', 409, 'mechanics_enable_confirmation_required'))
      .mockResolvedValueOnce({ ok: true })
    mocks.confirm.mockResolvedValueOnce(confirmed)
    await expect(useModuleEnable()('demo')).resolves.toBe(confirmed)
    expect(mocks.enable.mock.calls).toEqual(confirmed ? [['demo'], ['demo', true]] : [['demo']])
  })
})
