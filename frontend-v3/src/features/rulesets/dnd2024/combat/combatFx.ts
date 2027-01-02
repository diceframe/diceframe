import type { JsonRecord } from '@/api/modules/rulesetGameplay'

export type CombatFxKind = 'projectile' | 'burst' | 'crit' | 'heal' | 'miss'

export type CombatDamageTone =
  | 'fire'
  | 'cold'
  | 'lightning'
  | 'acid'
  | 'poison'
  | 'radiant'
  | 'necrotic'
  | 'psychic'
  | 'force'
  | 'thunder'
  | 'physical'

export interface CombatFxItem {
  key: string
  kind: CombatFxKind
  sourceId?: string
  targetId: string
  tone: CombatDamageTone
  color: string
  glow: string
  delay: number
}

const DAMAGE_TONE_HSL: Record<CombatDamageTone, { color: string; glow: string }> = {
  fire: { color: 'hsl(22 96% 62%)', glow: 'hsl(14 96% 52% / 0.55)' },
  cold: { color: 'hsl(196 92% 72%)', glow: 'hsl(202 90% 56% / 0.55)' },
  lightning: { color: 'hsl(214 98% 74%)', glow: 'hsl(220 96% 60% / 0.6)' },
  acid: { color: 'hsl(92 86% 58%)', glow: 'hsl(96 86% 44% / 0.55)' },
  poison: { color: 'hsl(134 72% 52%)', glow: 'hsl(138 72% 38% / 0.52)' },
  radiant: { color: 'hsl(46 98% 72%)', glow: 'hsl(42 96% 56% / 0.62)' },
  necrotic: { color: 'hsl(282 78% 66%)', glow: 'hsl(276 74% 46% / 0.55)' },
  psychic: { color: 'hsl(318 86% 68%)', glow: 'hsl(312 82% 50% / 0.55)' },
  force: { color: 'hsl(252 92% 74%)', glow: 'hsl(256 88% 58% / 0.55)' },
  thunder: { color: 'hsl(232 82% 72%)', glow: 'hsl(236 80% 54% / 0.55)' },
  physical: { color: 'hsl(38 92% 70%)', glow: 'hsl(10 88% 58% / 0.52)' },
}

const HEAL_PALETTE = { color: 'hsl(146 80% 64%)', glow: 'hsl(148 80% 48% / 0.55)' }
const CRIT_PALETTE = { color: 'hsl(44 100% 68%)', glow: 'hsl(32 100% 54% / 0.72)' }
const MISS_PALETTE = { color: 'hsl(210 22% 76%)', glow: 'hsl(210 18% 58% / 0.35)' }
const ATTACK_KINDS = new Set(['attack', 'spell_attack'])
const STEP_S = 0.22

export function normalizeDamageTone(raw?: unknown): CombatDamageTone {
  const key = String(raw || '').trim().toLowerCase()
  if (key in DAMAGE_TONE_HSL) return key as CombatDamageTone
  if (key.includes('fire') || key.includes('flame') || key.includes('火')) return 'fire'
  if (key.includes('cold') || key.includes('ice') || key.includes('frost') || key.includes('冰') || key.includes('寒')) return 'cold'
  if (key.includes('lightn') || key.includes('shock') || key.includes('电') || key.includes('雷')) return 'lightning'
  if (key.includes('acid') || key.includes('酸')) return 'acid'
  if (key.includes('poison') || key.includes('venom') || key.includes('毒')) return 'poison'
  if (key.includes('radiant') || key.includes('holy') || key.includes('光')) return 'radiant'
  if (key.includes('necrot') || key.includes('shadow') || key.includes('暗') || key.includes('死灵')) return 'necrotic'
  if (key.includes('psych') || key.includes('mind') || key.includes('心灵')) return 'psychic'
  if (key.includes('force') || key.includes('力场')) return 'force'
  if (key.includes('thunder') || key.includes('sonic') || key.includes('音')) return 'thunder'
  return 'physical'
}

/**
 * Pure presentation helper: turns server-resolved combat events into transient
 * visual FX cues (projectiles, elemental impact bursts, crit flares, heal blooms).
 */
export function combatFxFromEvents(
  events: JsonRecord[],
  fallbackActorId: string,
  batch: number,
): CombatFxItem[] {
  const out: CombatFxItem[] = []
  let activeAttacker = fallbackActorId
  let step = 0

  for (const event of events) {
    const type = String(event.type || '')
    if (type === 'check.resolved') {
      const kind = String(event.kind || '')
      if (!ATTACK_KINDS.has(kind)) continue
      const sourceId = String(event.actor_id || fallbackActorId || '')
      const targetId = String(event.target_id || '')
      if (sourceId) activeAttacker = sourceId
      if (!targetId) continue
      const tone = normalizeDamageTone(event.damage_type || (kind === 'spell_attack' ? 'force' : 'physical'))
      const palette = event.success ? DAMAGE_TONE_HSL[tone] : MISS_PALETTE
      if (sourceId && sourceId !== targetId) {
        out.push({
          key: `fx-${batch}-${out.length}`,
          kind: 'projectile',
          sourceId,
          targetId,
          tone,
          color: palette.color,
          glow: palette.glow,
          delay: step * STEP_S,
        })
      }
      if (!event.success) {
        out.push({
          key: `fx-${batch}-${out.length}`,
          kind: 'miss',
          sourceId: sourceId || undefined,
          targetId,
          tone,
          color: MISS_PALETTE.color,
          glow: MISS_PALETTE.glow,
          delay: step * STEP_S + 0.08,
        })
        step += 1
      }
    } else if (type === 'resource.changed' && event.resource === 'hp') {
      const targetId = String(event.target_id || '')
      const delta = Number(event.delta || 0)
      if (!targetId || delta === 0) continue
      const sourceId = String(event.source_id || event.actor_id || activeAttacker || '')
      if (delta < 0) {
        const tone = normalizeDamageTone(event.damage_type)
        const isCrit = Boolean(event.critical)
        const palette = isCrit ? CRIT_PALETTE : DAMAGE_TONE_HSL[tone]
        if (sourceId && sourceId !== targetId && !out.some(f => f.kind === 'projectile' && f.targetId === targetId)) {
          out.push({
            key: `fx-${batch}-${out.length}`,
            kind: 'projectile',
            sourceId,
            targetId,
            tone,
            color: palette.color,
            glow: palette.glow,
            delay: step * STEP_S,
          })
        }
        out.push({
          key: `fx-${batch}-${out.length}`,
          kind: isCrit ? 'crit' : 'burst',
          sourceId: sourceId || undefined,
          targetId,
          tone,
          color: palette.color,
          glow: palette.glow,
          delay: step * STEP_S + 0.1,
        })
        step += 1
      } else if (delta > 0) {
        out.push({
          key: `fx-${batch}-${out.length}`,
          kind: 'heal',
          sourceId: sourceId || undefined,
          targetId,
          tone: 'radiant',
          color: HEAL_PALETTE.color,
          glow: HEAL_PALETTE.glow,
          delay: step * STEP_S,
        })
        step += 1
      }
    }
  }
  return out
}

export function combatFxLifetimeMs(items: CombatFxItem[]): number {
  const last = items.reduce((max, item) => Math.max(max, item.delay), 0)
  return Math.round((last + 1.05) * 1000)
}
