import type { AdventureChoiceLockHint } from '@/pages/play/playAdventureHelpers'

export interface BondItem {
  name?: string
  subject?: string
  tier: string
  score?: number | null
  last_delta?: number
  note?: string
}

type TranslateFn = (key: string, params?: Record<string, unknown>) => string

export function resolveBondName(bond: BondItem): string {
  return String(bond.name || bond.subject || '').trim()
}

export function clampAffectionPercent(score: number | null | undefined): number {
  if (typeof score !== 'number' || !Number.isFinite(score)) return 50
  const clamped = Math.max(-100, Math.min(100, score))
  return Math.round(((clamped + 100) / 200) * 100)
}

export function resolveBondTierLabel(tier: string, t: TranslateFn): string {
  const key = String(tier || '').trim().toLowerCase()
  if (key === 'devoted') return t('chronicleBondTierDevoted')
  if (key === 'trusted') return t('chronicleBondTierTrusted')
  if (key === 'friendly') return t('chronicleBondTierFriendly')
  if (key === 'wary') return t('chronicleBondTierWary')
  if (key === 'hostile') return t('chronicleBondTierHostile')
  return t('chronicleBondTierNeutral')
}

export function resolveBondBadgeVariant(tier: string): 'success' | 'accent' | 'warning' | 'danger' | 'neutral' {
  const key = String(tier || '').trim().toLowerCase()
  if (key === 'devoted' || key === 'trusted') return 'success'
  if (key === 'friendly') return 'accent'
  if (key === 'wary') return 'warning'
  if (key === 'hostile') return 'danger'
  return 'neutral'
}

export function formatLockHint(hint: AdventureChoiceLockHint, t: TranslateFn): string {
  if (hint.type === 'affection.score' && hint.subject && typeof hint.required === 'number') {
    const currentVal = typeof hint.current === 'number' && Number.isFinite(hint.current) ? hint.current : 0
    return t('galChoiceLockedHint', {
      subject: hint.subject,
      required: hint.required,
      current: currentVal,
    })
  }
  return t('galChoiceLockedGeneric')
}
