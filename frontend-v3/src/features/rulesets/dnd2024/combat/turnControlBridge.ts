import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'

export interface TurnControlReceipt {
  receipt_ref?: string
  intent_type?: string
  checks?: Array<Record<string, unknown>>
  damage?: Array<{ amount?: number; damage_type?: string }>
  positions?: Array<Record<string, unknown>>
  ledger_confirmed?: boolean
  [key: string]: unknown
}

export interface TurnControlProjection {
  actor_ref?: string | null
  decision_session_id?: string | null
  combat_revision?: number | null
  controller_epoch?: number | null
  controller_mode?: string | null
  can_control?: boolean
  outcome_receipt?: TurnControlReceipt | null
  latest_receipt?: TurnControlReceipt | null
  session_state?: string | null
  timeline_id?: string | null
  configured?: boolean
  legal_choice_types?: string[]
  [key: string]: unknown
}

export const B04_TURN_INTENT_TYPES = [
  'attack', 'move', 'dodge', 'dash', 'disengage', 'hide', 'end_turn', 'spellcasting',
] as const

const TURN_INTENT_SET = new Set<string>(B04_TURN_INTENT_TYPES)

// Restricted compatibility fallback ONLY when an older payload omits `turn_control`
// entirely (never bare isGm, and never when the server sent can_control=false).
const LEGACY_TURN_TYPES = new Set<string>([
  'attack', 'move', 'cast_spell', 'spellcasting',
])

const RECEIPT_LABEL_KEYS: Record<string, string> = {
  attack: 'turnControlAttack',
  move: 'combatMoveBtn',
  dodge: 'combatDodge',
  dash: 'combatDash',
  disengage: 'combatDisengage',
  hide: 'combatHide',
  end_turn: 'combatEndTurn',
  spellcasting: 'combatEnemySpellcastingLabel',
}

export function extractTurnControl(gameplay: JsonRecord | null | undefined): TurnControlProjection | null | undefined {
  if (!gameplay || typeof gameplay !== 'object' || !('turn_control' in gameplay)) return undefined
  const raw = gameplay.turn_control
  return raw && typeof raw === 'object' && !Array.isArray(raw)
    ? (raw as TurnControlProjection)
    : null
}

export function isEnemyTurnActor(
  currentActorId: string,
  currentActor?: { kind?: string; side?: string } | null,
): boolean {
  if (!currentActorId) return false
  if (currentActor?.kind === 'player' || currentActor?.side === 'party') {
    return false
  }
  return currentActorId.startsWith('enemy:')
    || currentActor?.kind === 'enemy'
    || currentActor?.side === 'enemy'
}

export function canControlCurrentTurn(
  turnControl: TurnControlProjection | null | undefined,
  currentActorId: string,
): boolean {
  if (!turnControl || turnControl.can_control !== true) return false
  if (typeof turnControl.decision_session_id !== 'string' || !turnControl.decision_session_id) return false
  if (turnControl.actor_ref && currentActorId && String(turnControl.actor_ref) !== currentActorId) return false
  return true
}

export function resolveIsOwnTurn(args: {
  isGm?: boolean
  actorId: string
  currentActorId: string
  currentActor?: { kind?: string; side?: string } | null
  turnControl?: TurnControlProjection | null
  actions?: ReadonlyArray<{ type?: string; actor_id?: string }>
}): boolean {
  const { actorId, currentActorId } = args
  if (currentActorId) {
    const shortId = actorId.startsWith('player:') ? actorId.slice('player:'.length) : actorId
    if (currentActorId === actorId || currentActorId === `player:${shortId}`) return true
  }
  if (!isEnemyTurnActor(currentActorId, args.currentActor)) return false
  if (args.turnControl !== undefined) {
    return Boolean(args.isGm && canControlCurrentTurn(args.turnControl, currentActorId))
  }
  return Boolean(
    args.isGm
    && args.actions?.some(row => (
      row.actor_id === currentActorId && LEGACY_TURN_TYPES.has(String(row.type || ''))
    )),
  )
}

export function filterDockActions(
  actions: RulesetCombatAction[],
  opts: { currentActorId: string; isEnemyTurn: boolean; canControl: boolean; turnControlDeclared?: boolean },
): RulesetCombatAction[] {
  if (opts.turnControlDeclared === false || !opts.isEnemyTurn) return actions
  if (opts.canControl) {
    return actions.filter(row => (
      TURN_INTENT_SET.has(String(row.type || ''))
      && (!row.actor_id || row.actor_id === opts.currentActorId)
    ))
  }
  return actions.filter(row => (
    row.actor_id !== opts.currentActorId && !TURN_INTENT_SET.has(String(row.type || ''))
  ))
}

export function withTurnFences(
  payload: JsonRecord,
  turnControl: TurnControlProjection | null | undefined,
  currentActorId: string,
): JsonRecord {
  if (!TURN_INTENT_SET.has(String(payload.type || ''))) return { ...payload }
  if (!canControlCurrentTurn(turnControl, currentActorId)) return { ...payload }
  const tc = turnControl!
  return {
    ...payload,
    actor_id: payload.actor_id || tc.actor_ref || currentActorId,
    session_id: tc.decision_session_id,
    idempotency_key: typeof payload.idempotency_key === 'string' && payload.idempotency_key
      ? payload.idempotency_key
      : (globalThis.crypto?.randomUUID?.() || `turn-${Date.now()}-${Math.random().toString(16).slice(2)}`),
    ...(typeof tc.combat_revision === 'number' ? { combat_revision: tc.combat_revision } : {}),
    ...(typeof tc.controller_epoch === 'number' ? { controller_epoch: tc.controller_epoch } : {}),
    ...(typeof tc.timeline_id === 'string' && tc.timeline_id ? { timeline_id: tc.timeline_id } : {}),
  }
}

export function receiptLabelKey(type: string): string {
  return RECEIPT_LABEL_KEYS[type] || 'turnControlIntentGeneric'
}

export function receiptDamageTotal(receipt: { damage?: unknown } | null | undefined): number {
  if (!receipt || !Array.isArray(receipt.damage)) return 0
  return receipt.damage.reduce((sum: number, row: unknown) => {
    const amount = row && typeof row === 'object' && 'amount' in row ? Number(row.amount) : NaN
    return Number.isFinite(amount) ? sum + amount : sum
  }, 0)
}
