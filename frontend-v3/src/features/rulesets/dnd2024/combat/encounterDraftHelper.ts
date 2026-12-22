import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { DraftEnemy } from './EncounterEnemyEditorModal.vue'

export function buildDraftEnemies(proposal: JsonRecord): DraftEnemy[] {
  const list = Array.isArray(proposal.enemies) ? (proposal.enemies as JsonRecord[]) : []
  return list.map((e, idx) => ({
    id: String(e.id || `enemy-${idx + 1}`),
    name: String(e.name || `Enemy ${idx + 1}`),
    hp: Number(e.hp || 10),
    armor_class: Number(e.armor_class || 12),
    speed: Number(e.speed || 30),
    position: Number(e.position || 25),
    initiative_modifier: Number(e.initiative_modifier || 0),
    ...(e.challenge_rating !== undefined && e.challenge_rating !== null && e.challenge_rating !== ''
      ? { challenge_rating: e.challenge_rating as string | number }
      : {}),
    ...(e.cr !== undefined && e.cr !== null && e.cr !== ''
      ? { cr: e.cr as string | number }
      : {}),
    ...(typeof e.monster_ref === 'string' && e.monster_ref.trim()
      ? { monster_ref: e.monster_ref.trim() }
      : {}),
    ...(typeof e.size === 'string' && e.size.trim() ? { size: e.size.trim() } : {}),
    raw: { ...e },
    attacks: Array.isArray(e.attacks)
      ? (e.attacks as JsonRecord[]).map((a, ai) => ({
          id: String(a.id || `attack-${ai + 1}`),
          name: String(a.name || ''),
          attack_bonus: Number(a.attack_bonus || 0),
          damage: String(a.damage || '1d6'),
          range: Number(a.range || 5),
          long_range: Number(a.long_range || a.range || 5),
        }))
      : [],
    selected: true,
    quantity: 1,
  }))
}

export function expandDraftEnemies(draft: DraftEnemy[]): JsonRecord[] {
  const expanded: JsonRecord[] = []
  const used = new Set<string>()
  const claimId = (base: string) => {
    let candidate = base
    let suffix = 2
    while (used.has(candidate)) candidate = `${base}-${suffix++}`
    used.add(candidate)
    return candidate
  }
  for (const enemy of draft) {
    if (!enemy.selected) continue
    const qty = Math.max(1, Math.floor(Number(enemy.quantity) || 1))
    for (let i = 0; i < qty; i += 1) {
      const base = enemy.raw ? { ...enemy.raw } : {}
      expanded.push({
        ...base,
        id: claimId(enemy.id || `enemy-${expanded.length + 1}`),
        name: enemy.name,
        hp: enemy.hp,
        armor_class: enemy.armor_class,
        speed: enemy.speed,
        position: enemy.position,
        initiative_modifier: enemy.initiative_modifier,
        ...(enemy.challenge_rating !== undefined ? { challenge_rating: enemy.challenge_rating } : {}),
        ...(enemy.cr !== undefined ? { cr: enemy.cr } : {}),
        ...(enemy.monster_ref ? { monster_ref: enemy.monster_ref } : {}),
        ...(enemy.size || typeof base.size === 'string' ? { size: enemy.size || base.size } : {}),
        attacks: enemy.attacks.map(a => ({ ...a })),
      })
    }
  }
  return expanded
}
