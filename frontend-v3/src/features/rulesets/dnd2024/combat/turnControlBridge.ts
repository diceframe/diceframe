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

export interface TurnSequenceStep {
  step_index?: number
  step_id?: string
  attack_id?: string
  kind?: string
  [key: string]: unknown
}

export interface TurnSequenceProgress {
  sequence_id?: string
  actor_id?: string
  action_id?: string
  total_steps?: number
  current_step?: TurnSequenceStep | null
  remaining_steps?: TurnSequenceStep[]
  completed_step_ids?: string[]
  receipt_refs?: string[]
  last_receipt_ref?: string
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
  sequence_progress?: TurnSequenceProgress | null
  [key: string]: unknown
}

// C03: a managed Multiattack starts a pausable step sequence; its follow-up
// steps are ordinary `attack` intents fenced by sequence_id / step_id.
export const B04_TURN_INTENT_TYPES = [
  'attack', 'multiattack', 'move', 'dodge', 'dash', 'disengage', 'hide', 'end_turn', 'spellcasting',
] as const

const TURN_INTENT_SET = new Set<string>(B04_TURN_INTENT_TYPES)

// Restricted compatibility fallback ONLY when an older payload omits `turn_control`
// entirely (never bare isGm, and never when the server sent can_control=false).
const LEGACY_TURN_TYPES = new Set<string>([
  'attack', 'move', 'cast_spell', 'spellcasting',
])

const RECEIPT_LABEL_KEYS: Record<string, string> = {
  attack: 'turnControlAttack',
  multiattack: 'turnControlMultiattack',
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

export function sequenceProgressOf(
  turnControl: TurnControlProjection | null | undefined,
): TurnSequenceProgress | null {
  const raw = turnControl?.sequence_progress
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const progress = raw as TurnSequenceProgress
  if (typeof progress.sequence_id !== 'string' || !progress.sequence_id) return null
  if (!progress.current_step || typeof progress.current_step !== 'object') return null
  return progress
}

function sequenceActionRow(
  row: RulesetCombatAction, progress: TurnSequenceProgress,
): RulesetCombatAction | null {
  const type = String(row.type || '')
  // While a sequence is open no fresh whole-batch Multiattack is offered.
  if (type === 'multiattack') return null
  if (type !== 'attack') return row
  const step = progress.current_step
  const attackId = String(step?.attack_id || '')
  const weapons = (row.weapons || []).filter(weapon => (
    !attackId || String(weapon.id || weapon.weapon_ref || '') === attackId
  ))
  if (!weapons.length) return null
  const targets = (row.targets || []).filter(target => (
    target.is_dead !== true && (target.hp === undefined || Number(target.hp) > 0)
  ))
  return { ...row, weapons, targets }
}

export function filterDockActions(
  actions: RulesetCombatAction[],
  opts: {
    currentActorId: string
    isEnemyTurn: boolean
    canControl: boolean
    turnControlDeclared?: boolean
    turnControl?: TurnControlProjection | null
  },
): RulesetCombatAction[] {
  if (opts.turnControlDeclared === false || !opts.isEnemyTurn) return actions
  if (opts.canControl) {
    const progress = sequenceProgressOf(opts.turnControl)
    return actions
      .filter(row => (
        TURN_INTENT_SET.has(String(row.type || ''))
        && (!row.actor_id || row.actor_id === opts.currentActorId)
      ))
      .map(row => (progress ? sequenceActionRow(row, progress) : row))
      .filter((row): row is RulesetCombatAction => row !== null)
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
  const fenced: JsonRecord = {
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
  // C03: a continuation Attack step must carry the active sequence fences;
  // explicit client values win so idempotent retries stay byte-identical.
  const progress = sequenceProgressOf(tc)
  const step = progress?.current_step
  if (String(payload.type || '') === 'attack' && progress && step) {
    fenced.sequence_id = typeof payload.sequence_id === 'string' && payload.sequence_id
      ? payload.sequence_id
      : String(progress.sequence_id || '')
    fenced.step_id = typeof payload.step_id === 'string' && payload.step_id
      ? payload.step_id
      : String(step.step_id || '')
    if (!fenced.action_id) fenced.action_id = String(progress.action_id || '')
  }
  return fenced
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
