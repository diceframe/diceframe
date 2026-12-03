import { ref } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useInstalledPlugins } from '../src/features/plugins/useInstalledPlugins'

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  updateConfig: vi.fn(),
  clearPluginTheme: vi.fn(),
  applyThemesFromPlugin: vi.fn(async () => null),
  toastError: vi.fn(),
  pluginThemes: { value: [] as Array<{ id: string; plugin_id: string }> },
  pluginThemeId: { value: '' },
}))

vi.mock('@/api/plugins', () => ({
  pluginApi: { list: mocks.list, updateConfig: mocks.updateConfig, setRunning: vi.fn() },
}))
vi.mock('@/composables/useToast', () => ({
  useToast: () => ({ success: vi.fn(), error: mocks.toastError, info: vi.fn(), warning: vi.fn() }),
}))
vi.mock('@/composables/useLocale', () => ({
  useLocale: () => ({ t: (key: string) => key }),
}))
vi.mock('@/composables/useConfirm', () => ({
  useConfirm: () => ({ confirm: vi.fn(async () => true) }),
}))
vi.mock('@/composables/useTheme', () => ({
  useTheme: () => ({
    pluginThemes: mocks.pluginThemes,
    pluginThemeId: mocks.pluginThemeId,
    applyThemesFromPlugin: mocks.applyThemesFromPlugin,
    clearPluginTheme: mocks.clearPluginTheme,
  }),
}))
vi.mock('../src/features/plugins/installEnable', () => ({
  promptEnableAfterInstall: vi.fn(),
}))

function plugin(enabled = true) {
  return {
    id: 'theme-pack',
    name: 'Theme Pack',
    plugin_type: 'theme',
    config: { enabled },
    config_schema: { type: 'object', properties: {} },
    schema: { type: 'object', properties: {} },
  }
}

describe('installed theme plugin toggling', () => {
  beforeEach(() => {
    mocks.list.mockReset()
    mocks.updateConfig.mockReset()
    mocks.clearPluginTheme.mockReset()
    mocks.applyThemesFromPlugin.mockReset()
    mocks.pluginThemes.value = [
      { id: 'theme-a', plugin_id: 'theme-pack' },
      { id: 'theme-b', plugin_id: 'theme-pack' },
    ]
    mocks.pluginThemeId.value = 'theme-b'
    mocks.list.mockResolvedValue({ plugins: [plugin()] })
  })

  it('clears the selected theme even when it is not the first theme of the plugin', async () => {
    const busy = ref('')
    const installed = useInstalledPlugins(busy, async () => undefined, async () => undefined, ref(''))
    await installed.load()
    mocks.updateConfig.mockResolvedValue({ ok: true })

    await installed.toggleEnabled(installed.plugins.value[0], false)

    expect(mocks.clearPluginTheme).toHaveBeenCalledTimes(1)
  })

  it('does not act on the optimistic config when saving fails', async () => {
    const busy = ref('')
    const installed = useInstalledPlugins(busy, async () => undefined, async () => undefined, ref(''))
    await installed.load()
    mocks.updateConfig.mockRejectedValue(new Error('offline'))

    await installed.toggleEnabled(installed.plugins.value[0], false)

    expect(mocks.clearPluginTheme).not.toHaveBeenCalled()
    expect(mocks.toastError).toHaveBeenCalled()
    expect(mocks.list).toHaveBeenCalledTimes(2)
  })
})