import type { ModuleMarketItem } from './api'

export function isMarketVersionBlocked(item: ModuleMarketItem): boolean {
  return item.installable === false || Boolean(item.needs_core_update || item.verification_error)
}

export function canApplyMarketVersion(item: ModuleMarketItem): boolean {
  return !isMarketVersionBlocked(item) && (!item.installed || Boolean(item.update_available))
}
