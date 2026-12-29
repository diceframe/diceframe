import type { ComputedRef, Ref } from 'vue'
import type { WorkbenchApi } from './api'
import type { AbilityRollState } from './abilityRoll'
import type { AbilityKey, ContentLocale, PlanInputs, WorkbenchDraft } from './draft'
import type { WorkbenchFailure } from './errors'
import type { StorageLike } from './storage'
import type { WorkbenchPage, WorkbenchUiState } from './uiState'
import type {
  AbilityRoll,
  CharacterPlan,
  CommitResult,
  DepthLayer,
  Evaluation,
  Issue,
  PersonaSlotKey,
  PlanMode,
  Readiness,
  Requirement,
  SheetResult,
  WorkbenchTarget,
} from './types.gen'

export type PlanStatus = 'idle' | 'loading' | 'fresh' | 'error'
export type EvaluationStatus = 'idle' | 'pending' | 'fresh' | 'stale' | 'error'
export type CommitStatus = 'idle' | 'committing' | 'committed' | 'error'

export interface CharacterWorkbenchOptions {
  ruleId: string
  mode: PlanMode
  /** Rule content language, written into `draft.locale` and the storage key. */
  contentLocale: ContentLocale
  target?: WorkbenchTarget | null
  targetLevel?: number | null
  scope?: string
  initialDraft?: WorkbenchDraft | null
  api?: WorkbenchApi
  storage?: StorageLike | null
  /** Storage for per-character read markers; defaults to `storage`. */
  seenStorage?: StorageLike | null
  debounceMs?: number
  migrateLegacy?: boolean
  now?: () => number
}

export interface RollAbilitiesOptions {
  confirmReplaceAdjusted?: boolean
}

export interface RollAbilitiesResult {
  status: 'rolled' | 'needs_confirm' | 'busy' | 'failed'
  roll?: AbilityRoll
  error?: WorkbenchFailure
}

export interface CharacterWorkbench {
  readonly ruleId: string
  readonly mode: PlanMode
  readonly contentLocale: ContentLocale
  readonly target: WorkbenchTarget | null
  draft: Ref<WorkbenchDraft>
  draftRevision: Ref<number>
  plan: Ref<CharacterPlan | null>
  planStatus: Ref<PlanStatus>
  evaluation: Ref<Evaluation | null>
  evaluationStatus: Ref<EvaluationStatus>
  lastError: Ref<WorkbenchFailure | null>
  requiresReload: Ref<boolean>
  isRolling: Ref<boolean>
  lastCommit: Ref<CommitResult | null>
  commitStatus: Ref<CommitStatus>
  restored: Ref<boolean>
  restoredFromLegacy: Ref<boolean>
  ui: Ref<WorkbenchUiState>
  canUndoDraft: ComputedRef<boolean>
  canRedoDraft: ComputedRef<boolean>
  canUndoUi: ComputedRef<boolean>
  canRedoUi: ComputedRef<boolean>
  readiness: ComputedRef<Readiness | null>
  issues: ComputedRef<Issue[]>
  abilityRequirement: ComputedRef<Requirement | null>
  personaRequirement: ComputedRef<Requirement | null>
  abilityRollState: ComputedRef<AbilityRollState>
  currentPlanInputs: ComputedRef<PlanInputs>
  open(): Promise<void>
  refresh(): Promise<void>
  refreshPlan(): Promise<boolean>
  requestEvaluate(): Promise<void>
  setDraftField(path: string, value: unknown): boolean
  patchDraft(patch: Record<string, unknown>, options?: { recordHistory?: boolean }): boolean
  undoDraft(): boolean
  redoDraft(): boolean
  setDepth(depth: DepthLayer): void
  setPage(page: WorkbenchPage, options?: { record?: boolean }): boolean
  followRequirement(requirement: Requirement): void
  followDraftField(path: string): void
  toggleOverride(requirementId: string, expanded: boolean): void
  clearOverride(requirementId: string): boolean
  undoUi(): boolean
  redoUi(): boolean
  rollAbilities(options?: RollAbilitiesOptions): Promise<RollAbilitiesResult>
  assignAbilities(map: Partial<Record<AbilityKey, number>>): boolean
  setBaseAbility(key: AbilityKey, value: number): boolean
  assignRecommendedAbilities(): boolean
  enterManualEntry(values: number[]): boolean
  abandonRollRecord(): boolean
  setPersonaField(field: PersonaSlotKey, text: string): boolean
  commit(): Promise<CommitResult | null>
  loadSheet(character: Record<string, unknown>): Promise<SheetResult>
  markSeen(characterId: string): void
  isSeen(characterId: string): boolean
  loadSeenPages(characterId: string, revision: string): WorkbenchPage[]
  markPageSeen(characterId: string, revision: string, page: WorkbenchPage): void
  migrateLegacySeenPages(characterId: string, revision: string): void
  dismissError(): void
  flushPersistence(): void
  flushScheduled(): Promise<void>
  dispose(): void
}
