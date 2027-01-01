import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PluginInstalledRow from '../PluginInstalledRow.vue'
import { i18n, useAppLocale } from '@/lib/i18n'
import type { PluginInfo, PluginRuntimeStatus } from '@/api/types'

function mountRow(plugin: Partial<PluginInfo>) {
  useAppLocale().locale.value = 'zh-CN'
  return mount(PluginInstalledRow, {
    props: {
      plugin: {
        id: 'wild-runtime',
        name: 'Wilderness Runtime',
        version: '0.2.1',
        plugin_type: 'ruleset-runtime',
        enabled: true,
        has_entrypoint: true,
        running: false,
        ...plugin,
      } satisfies PluginInfo,
      busy: false,
      taskRunning: false,
      typeLabel: '规则运行时',
    },
    global: { plugins: [i18n] },
  })
}

describe('Plugin installed row runtime registration status', () => {
  it('shows a registered runtime with its runtime id', () => {
    const status: PluginRuntimeStatus = {
      runtime_id: 'modern-wilderness:core',
      state: 'registered',
      error: '',
      checked_at: 1767225600,
    }
    const text = mountRow({ runtime_status: status }).text()
    expect(text).toContain('运行时已注册')
    expect(text).toContain('modern-wilderness:core')
    expect(text).not.toContain('运行时注册失败')
  })

  it('shows the registration failure reason when the runtime probe fails', () => {
    const status: PluginRuntimeStatus = {
      runtime_id: 'modern-wilderness:core',
      state: 'failed',
      error: 'failed to start runtime process',
      checked_at: 1767225600,
    }
    const text = mountRow({ runtime_status: status }).text()
    expect(text).toContain('运行时注册失败')
    expect(text).toContain('failed to start runtime process')
  })

  it('shows a disabled runtime as not registered yet', () => {
    const text = mountRow({ runtime_status: { runtime_id: 'modern-wilderness:core', state: 'disabled', error: '' } }).text()
    expect(text).toContain('运行时未启用')
  })

  it('does not render any runtime status line for other plugin types', () => {
    const text = mountRow({ plugin_type: 'tool', runtime_status: undefined }).text()
    expect(text).not.toContain('运行时已注册')
    expect(text).not.toContain('运行时注册失败')
    expect(text).not.toContain('运行时未启用')
  })
})
