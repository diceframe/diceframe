import { describe, expect, it } from 'vitest'
import { buildPluginUpdateMap, comparePluginVersions, resolvePluginUpdate } from '../pluginCatalog'

describe('pluginCatalog update detection', () => {
  it('compares semantic versions including prereleases and leading v', () => {
    expect(comparePluginVersions('1.5.0', '1.4.2')).toBeGreaterThan(0)
    expect(comparePluginVersions('v1.5.0', '1.5.0')).toBe(0)
    expect(comparePluginVersions('1.5.0', '1.5.0-beta.1')).toBeGreaterThan(0)
    expect(comparePluginVersions('1.4.9', '1.5.0')).toBeLessThan(0)
  })

  it('detects version upgrades and commit sha updates for installed plugins', () => {
    const map = buildPluginUpdateMap(
      [
        { id: 'qq-napcat', name: 'OneBot', version: '1.4.0' },
        { id: 'theme-pack', name: 'Theme', version: '1.0.0' },
        { id: 'up-to-date', name: 'Fresh', version: '2.0.0' },
      ],
      [
        { id: 'qq-napcat', name: 'OneBot', version: '1.5.0', installed: true, installed_version: '1.4.0' },
        { id: 'theme-pack', name: 'Theme', version: '1.0.0', installed: true, commit_sha: 'abc2', installed_commit_sha: 'abc1' },
        { id: 'up-to-date', name: 'Fresh', version: '2.0.0', installed: true, commit_sha: 'same', installed_commit_sha: 'same' },
        { id: 'not-installed', name: 'Other', version: '3.0.0', installed: false },
      ],
    )
    expect(map['qq-napcat']?.hasUpdate).toBe(true)
    expect(map['qq-napcat']?.latestVersion).toBe('1.5.0')
    expect(map['theme-pack']?.hasUpdate).toBe(true)
    expect(map['up-to-date']?.hasUpdate).toBe(false)
    expect(map['not-installed']?.hasUpdate).toBe(false)
  })

  it('surfaces blockedReason when installable is false due to min_app_version', () => {
    const info = resolvePluginUpdate(
      {
        id: 'qq-napcat',
        version: '1.5.0',
        installed: true,
        installed_version: '1.4.0',
        installable: false,
        needs_core_update: true,
        min_app_version: '5.0.7',
      },
      { id: 'qq-napcat', name: 'OneBot', version: '1.4.0' },
    )
    expect(info.hasUpdate).toBe(true)
    expect(info.needsCoreUpdate).toBe(true)
    expect(info.minAppVersion).toBe('5.0.7')
    expect(info.blockedReason).toBe('5.0.7')
  })
})
