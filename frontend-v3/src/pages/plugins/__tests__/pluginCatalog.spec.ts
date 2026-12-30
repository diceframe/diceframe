import { describe, expect, it } from 'vitest'
import type { MarketplaceItem, PluginInfo } from '@/api/types'
import {
  buildPluginUpdateMap,
  comparePluginVersions,
  filterInstalledPlugins,
  filterMarketplacePlugins,
  pluginTypeCategory,
  resolvePluginUpdate,
} from '../pluginCatalog'

describe('pluginCatalog', () => {
  it('maps raw plugin types to user-facing categories', () => {
    expect(pluginTypeCategory('diceframe.channel.napcat')).toBe('channel')
    expect(pluginTypeCategory('ruleset')).toBe('ruleset')
    expect(pluginTypeCategory('content-pack')).toBe('content')
    expect(pluginTypeCategory('ui-theme')).toBe('theme')
    expect(pluginTypeCategory('tool-runner')).toBe('tool')
    expect(pluginTypeCategory('')).toBe('other')
  })

  it('filters installed plugins by category and search while excluding content packs', () => {
    const installed = [
      { id: 'a', name: 'Alpha Rules', plugin_type: 'ruleset', description: 'RPG rules' },
      { id: 'b', name: 'Beta Theme', plugin_type: 'theme', description: 'skin' },
      { id: 'c', name: 'Pack', plugin_type: 'content-pack', description: 'alpha' },
    ] satisfies PluginInfo[]

    expect(filterInstalledPlugins(installed, '', 'all').map(p => p.id)).toEqual(['a', 'b'])
    expect(filterInstalledPlugins(installed, 'alpha', 'all').map(p => p.id)).toEqual(['a'])
    expect(filterInstalledPlugins(installed, '', 'theme').map(p => p.id)).toEqual(['b'])
  })

  it('filters marketplace items by fallback category field and search', () => {
    const market: MarketplaceItem[] = [
      { id: 'm1', name: 'Rule Pack', category: 'ruleset', description: 'tarot' },
      { id: 'm2', name: 'Theme', plugin_type: 'theme', description: 'dark' },
      { id: 'm3', name: 'Skip', plugin_type: 'content-pack', description: 'tarot' },
    ]

    expect(filterMarketplacePlugins(market, '', 'all').map(i => i.id)).toEqual(['m1', 'm2'])
    expect(filterMarketplacePlugins(market, 'tarot', 'all').map(i => i.id)).toEqual(['m1'])
    expect(filterMarketplacePlugins(market, '', 'ruleset').map(i => i.id)).toEqual(['m1'])
  })
})

describe('pluginCatalog update detection', () => {
  it('compares semantic versions including prereleases, leading v, and 1..4 segment bounds', () => {
    expect(comparePluginVersions('1.5.0', '1.4.2')).toBeGreaterThan(0)
    expect(comparePluginVersions('v1.5.0', '1.5.0')).toBe(0)
    expect(comparePluginVersions('1.5.0', '1.5.0-beta.1')).toBeGreaterThan(0)
    expect(comparePluginVersions('1.4.9', '1.5.0')).toBeLessThan(0)
    expect(comparePluginVersions('1.2.3.4', '1.2.3.3')).toBeGreaterThan(0)
    expect(comparePluginVersions('1.2.3.4.5', '1.2.3.4')).toBe(0)
    expect(comparePluginVersions('1.2.3.4.5', '1.0.0')).toBe(0)
    expect(resolvePluginUpdate(
      {
        id: 'five-seg',
        version: '1.2.3.4.5',
        approved_commit: 'sha123',
        approved_release_tag: 'v1.2.3.4.5',
        installed: true,
        installed_version: '1.0.0',
      },
      { id: 'five-seg', name: 'Five', version: '1.0.0' },
    ).latestVersion).toBe('')
  })

  it('detects version upgrades from nested latest object and commit sha changes', () => {
    const map = buildPluginUpdateMap(
      [
        { id: 'qq-napcat', name: 'OneBot', version: '1.4.0' },
        { id: 'theme-pack', name: 'Theme', version: '1.0.0' },
        { id: 'pending-approval', name: 'Guarded', version: '1.0.0' },
        { id: 'up-to-date', name: 'Fresh', version: '2.0.0' },
      ],
      [
        { id: 'qq-napcat', name: 'OneBot', version: '1.4.0', latest: { version: '1.5.0', commit_sha: 'sha150', requires_approval: false }, installed: true, installed_version: '1.4.0' },
        { id: 'theme-pack', name: 'Theme', version: '1.0.0', installed: true, commit_sha: 'abc2', installed_commit_sha: 'abc1' },
        { id: 'pending-approval', name: 'Guarded', version: '1.0.0', latest: { version: '2.0.0', requires_approval: true }, installed: true, installed_version: '1.0.0' },
        { id: 'up-to-date', name: 'Fresh', version: '2.0.0', installed: true, commit_sha: 'same', installed_commit_sha: 'same' },
        { id: 'not-installed', name: 'Other', version: '3.0.0', installed: false },
      ],
    )
    expect(map['qq-napcat']?.hasUpdate).toBe(true)
    expect(map['qq-napcat']?.latestVersion).toBe('1.5.0')
    expect(map['theme-pack']?.hasUpdate).toBe(true)
    expect(map['pending-approval']?.hasUpdate).toBe(false)
    expect(map['up-to-date']?.hasUpdate).toBe(false)
    expect(map['not-installed']?.hasUpdate).toBe(false)
  })

  it('blocks update when needs_core_update is true even if backend keeps installable true', () => {
    const info = resolvePluginUpdate(
      {
        id: 'qq-napcat',
        version: '1.5.0',
        installed: true,
        installed_version: '1.4.0',
        installable: true,
        needs_core_update: true,
        min_app_version: '5.1.0',
        verification_error: '',
      },
      { id: 'qq-napcat', name: 'OneBot', version: '1.4.0' },
    )
    expect(info.hasUpdate).toBe(true)
    expect(info.needsCoreUpdate).toBe(true)
    expect(info.minAppVersion).toBe('5.1.0')
    expect(info.blockedReason).toBe('5.1.0')
  })

  it('surfaces verification_error when marketplace marks a plugin unavailable', () => {
    const info = resolvePluginUpdate(
      {
        id: 'paused-plugin',
        version: '1.2.0',
        installed: true,
        installed_version: '1.0.0',
        installable: false,
        needs_core_update: false,
        verification_error: 'Plugin distribution is paused by maintainer',
      },
      { id: 'paused-plugin', name: 'Paused', version: '1.0.0' },
    )
    expect(info.hasUpdate).toBe(true)
    expect(info.blockedReason).toBe('Plugin distribution is paused by maintainer')
    expect(info.verificationError).toBe('Plugin distribution is paused by maintainer')
  })

  it('uses approved_commit/approved_release_tag instead of unapproved latest for update detection', () => {
    const staleApproved = resolvePluginUpdate(
      {
        id: 'qq-napcat',
        version: '1.6.0',
        latest: { version: '1.6.0', commit_sha: 'sha160', requires_approval: false },
        approved_release_tag: 'v1.1.0',
        approved_commit: 'sha110',
        installed: true,
        installed_version: '1.5.0',
        installed_source: 'builtin',
      },
      { id: 'qq-napcat', name: 'OneBot', version: '1.5.0', source: 'builtin' },
    )
    expect(staleApproved.latestVersion).toBe('1.1.0')
    expect(staleApproved.hasUpdate).toBe(false)

    const newerApproved = resolvePluginUpdate(
      {
        id: 'qq-napcat',
        version: '1.7.0',
        approved_release_tag: 'v1.7.0',
        approved_commit: 'sha170',
        installed: true,
        installed_version: '1.5.0',
        installed_source: 'builtin',
      },
      { id: 'qq-napcat', name: 'OneBot', version: '1.5.0', source: 'builtin' },
    )
    expect(newerApproved.latestVersion).toBe('1.7.0')
    expect(newerApproved.hasUpdate).toBe(true)

    const nonSemverApproved = resolvePluginUpdate(
      {
        id: 'qq-napcat',
        version: '1.6.0',
        latest: { version: '1.6.0', commit_sha: 'sha160', requires_approval: false },
        approved_release_tag: 'release-2026-08',
        approved_commit: 'sha110',
        installed: true,
        installed_version: '1.5.0',
        installed_source: 'builtin',
      },
      { id: 'qq-napcat', name: 'OneBot', version: '1.5.0', source: 'builtin' },
    )
    expect(nonSemverApproved.latestVersion).toBe('')
    expect(nonSemverApproved.hasUpdate).toBe(false)
  })
})
