import type { MarketplaceItem, PluginInfo } from '@/api/types'

export type PluginCategory = 'channel' | 'ruleset' | 'content' | 'tool' | 'theme' | 'other'
export type PluginCategoryFilter = 'all' | Exclude<PluginCategory, 'other'>

export interface PluginUpdateInfo {
  isInstalled: boolean
  hasUpdate: boolean
  installedVersion: string
  latestVersion: string
  blockedReason: string
  needsCoreUpdate: boolean
  minAppVersion: string
  verificationError: string
}

export function pluginTypeCategory(raw?: string): PluginCategory {
  const s = String(raw || '').toLowerCase()
  if (s.includes('channel') || s.includes('bridge') || s.includes('adapter')) return 'channel'
  if (s.includes('rule')) return 'ruleset'
  if (s.includes('content') || s.includes('pack') || s.includes('module')) return 'content'
  if (s.includes('theme') || s.includes('skin')) return 'theme'
  if (s.includes('tool')) return 'tool'
  return 'other'
}

function parseSemver(raw?: string): { core: number[]; pre: string[] } | null {
  const cleaned = String(raw || '').trim().replace(/^v/i, '').split('+')[0] || ''
  if (!cleaned) return null
  const dashIdx = cleaned.indexOf('-')
  const corePart = dashIdx >= 0 ? cleaned.slice(0, dashIdx) : cleaned
  const prePart = dashIdx >= 0 ? cleaned.slice(dashIdx + 1) : ''
  if (!corePart || (dashIdx >= 0 && !prePart)) return null
  const rawCore = corePart.split('.')
  if (rawCore.length < 1 || rawCore.length > 4) return null
  const core = rawCore.map(part => (/^\d+$/.test(part) ? Number(part) : Number.NaN))
  if (core.some(n => !Number.isFinite(n))) return null
  const pre = prePart ? prePart.split('.') : []
  if (pre.some(seg => !seg)) return null
  return { core, pre: pre.map(seg => seg.toLowerCase()) }
}

/** Compare two semantic versions; returns >0 if a > b, <0 if a < b, 0 if equal or unparseable. */
export function comparePluginVersions(a?: string, b?: string): number {
  const pa = parseSemver(a)
  const pb = parseSemver(b)
  if (!pa || !pb) return 0
  const len = Math.max(pa.core.length, pb.core.length)
  for (let i = 0; i < len; i += 1) {
    const diff = (pa.core[i] ?? 0) - (pb.core[i] ?? 0)
    if (diff !== 0) return diff
  }
  if (!pa.pre.length && !pb.pre.length) return 0
  if (!pa.pre.length) return 1
  if (!pb.pre.length) return -1
  const preLen = Math.max(pa.pre.length, pb.pre.length)
  for (let i = 0; i < preLen; i += 1) {
    const sa = pa.pre[i]
    const sb = pb.pre[i]
    if (sa === undefined) return -1
    if (sb === undefined) return 1
    if (sa === sb) continue
    const na = /^\d+$/.test(sa) ? Number(sa) : null
    const nb = /^\d+$/.test(sb) ? Number(sb) : null
    if (na !== null && nb !== null) return na - nb
    if (na !== null) return -1
    if (nb !== null) return 1
    return sa < sb ? -1 : 1
  }
  return 0
}

export function resolvePluginUpdate(
  marketItem?: MarketplaceItem | null,
  installedPlugin?: PluginInfo | null,
): PluginUpdateInfo {
  const rec = (marketItem || {}) as Record<string, unknown>
  const latestObj = rec.latest && typeof rec.latest === 'object' ? (rec.latest as Record<string, unknown>) : null
  const useLatestRelease = Boolean(latestObj && latestObj.requires_approval !== true)
  const installedVersion = String(installedPlugin?.version || marketItem?.installed_version || '').trim()
  const approvedCommit = String(rec.approved_commit || '').trim()
  const rawApprovedTag = String(rec.approved_release_tag || rec.release_tag || '').trim().replace(/^v/i, '')
  const approvedVersion = String(
    rec.approved_version || (approvedCommit ? rawApprovedTag : ''),
  ).trim()
  const hasValidApproved = Boolean(approvedCommit && approvedVersion && parseSemver(approvedVersion))
  const latestVersion = approvedCommit
    ? (hasValidApproved ? approvedVersion : '')
    : String((useLatestRelease ? latestObj?.version : '') || marketItem?.version || '').trim()
  const latestCommitSha = approvedCommit
    ? approvedCommit
    : String((useLatestRelease ? latestObj?.commit_sha : '') || rec.commit_sha || '').trim()
  const isInstalled = Boolean(installedPlugin || marketItem?.installed)
  const installedSource = String(installedPlugin?.source || rec.installed_source || '').trim()

  let hasUpdate = false
  if (isInstalled && marketItem) {
    if (latestVersion && installedVersion) {
      const cmp = comparePluginVersions(latestVersion, installedVersion)
      if (cmp > 0) {
        hasUpdate = true
      } else if (cmp === 0 && installedSource !== 'builtin') {
        const installedSha = String(rec.installed_commit_sha || '').trim()
        if (latestCommitSha && installedSha && latestCommitSha !== installedSha) {
          hasUpdate = true
        }
      }
    }
  }

  const minAppVersion = String(rec.min_app_version || '').trim()
  const needsCoreUpdate = Boolean(rec.needs_core_update)
  const verificationError = String(rec.verification_error || '').trim()
  const isUninstallable = rec.installable === false
  const blockedReason = needsCoreUpdate
    ? (minAppVersion || 'core_update')
    : (verificationError || (isUninstallable ? 'unavailable' : ''))

  return {
    isInstalled,
    hasUpdate,
    installedVersion,
    latestVersion,
    blockedReason,
    needsCoreUpdate,
    minAppVersion,
    verificationError,
  }
}

export function buildPluginUpdateMap(
  installed: PluginInfo[],
  market: MarketplaceItem[],
): Record<string, PluginUpdateInfo> {
  const installedById = new Map<string, PluginInfo>()
  for (const p of installed) installedById.set(p.id, p)
  const out: Record<string, PluginUpdateInfo> = {}
  for (const item of market) {
    if (!item?.id) continue
    out[item.id] = resolvePluginUpdate(item, installedById.get(item.id))
  }
  return out
}

export function filterInstalledPlugins(
  installed: PluginInfo[],
  search: string,
  category: PluginCategoryFilter,
): PluginInfo[] {
  const q = search.trim().toLowerCase()
  return installed.filter(p => {
    if (String(p.plugin_type || '').toLowerCase() === 'content-pack') return false
    if (category !== 'all' && pluginTypeCategory(p.plugin_type) !== category) return false
    if (!q) return true
    return `${p.name} ${p.id} ${p.description || ''}`.toLowerCase().includes(q)
  })
}

export function filterMarketplacePlugins(
  market: MarketplaceItem[],
  search: string,
  category: PluginCategoryFilter,
): MarketplaceItem[] {
  const q = search.trim().toLowerCase()
  return market.filter(p => {
    const rec = p as unknown as Record<string, unknown>
    const rawType = String(rec.plugin_type || rec.category || '').toLowerCase()
    if (rawType === 'content-pack') return false
    if (category !== 'all' && pluginTypeCategory(rawType) !== category) return false
    if (!q) return true
    return `${p.name || ''} ${p.id} ${p.description || ''}`.toLowerCase().includes(q)
  })
}
