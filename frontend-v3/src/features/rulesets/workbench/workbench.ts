import { computed, getCurrentInstance, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import type { Ref } from 'vue'
import { createWorkbenchApi } from './api'
import { abilityRollState as deriveAbilityRollState, type AbilityRollState } from './abilityRoll'
import { createCommitAction } from './commitAction'
import {
  cloneDraft,
  cloneDraftValue,
  emptyDraft,
  getDraftPath,
  isPlainObject,
  planInputs,
  setDraftPath,
  type PlanInputs,
  type WorkbenchDraft,
} from './draft'
import type { WorkbenchFailure } from './errors'
import { createRequestController } from './requestController'
import { createRollController } from './rollController'
import {
  browserStorage,
  isCharacterSeen,
  loadDraft,
  loadSeenPages as loadSeenPagesFromStorage,
  loadUiState,
  markCharacterSeen,
  markPageSeen as markPageSeenInStorage,
  migrateLegacySeenPages as migrateLegacySeenPagesInStorage,
  saveDraft,
  saveUiState,
  type StorageLike,
  type WorkbenchStorageIdentity,
} from './storage'
import {
  defaultUiState,
  isWorkbenchPage,
  pageForDraftField,
  pageForRequirement,
  type WorkbenchPage,
  type WorkbenchUiState,
} from './uiState'
import type {
  CharacterPlan,
  CommitResult,
  DepthLayer,
  Evaluation,
  Issue,
  PersonaSlotKey,
  Readiness,
  Requirement,
  SheetResult,
} from './types.gen'
import type {
  CharacterWorkbench,
  CharacterWorkbenchOptions,
  CommitStatus,
  EvaluationStatus,
  PlanStatus,
} from './workbenchTypes'

export type {
  CharacterWorkbench,
  CharacterWorkbenchOptions,
  CommitStatus,
  EvaluationStatus,
  PlanStatus,
  RollAbilitiesOptions,
  RollAbilitiesResult,
} from './workbenchTypes'

const DRAFT_HISTORY_LIMIT = 50
const UI_HISTORY_LIMIT = 50
const PERSONA_FIELDS: readonly PersonaSlotKey[] = [
  'pronouns', 'appearance', 'personality', 'backstory', 'ideals', 'bonds', 'flaws',
]

export function createCharacterWorkbench(options: CharacterWorkbenchOptions): CharacterWorkbench {
  const { ruleId, mode, contentLocale } = options
  const target = options.target ?? null
  const targetLevel = options.targetLevel ?? null
  if (mode === 'advancement' && (target === null || targetLevel === null)) {
    throw new Error('advancement workbench requires target and targetLevel')
  }
  const debounceMs = Math.max(0, options.debounceMs ?? 0)
  const now = options.now ?? (() => Date.now())
  const storage: StorageLike | null = options.storage !== undefined ? options.storage : browserStorage()
  const seenStorage: StorageLike | null = options.seenStorage !== undefined ? options.seenStorage : storage
  const api = options.api ?? createWorkbenchApi(ruleId)
  const identity: WorkbenchStorageIdentity = { ruleId, contentLocale, scope: options.scope ?? 'new' }

  const loaded = loadDraft(storage, identity, {
    legacyLanguage: contentLocale,
    migrateLegacy: options.migrateLegacy,
    now,
  })
  const storedUi = loadUiState(storage, identity)
  const initialDraft = (): WorkbenchDraft => {
    if (loaded.draft) return cloneDraft(loaded.draft)
    const raw = options.initialDraft
    if (raw && isPlainObject(raw) && Object.keys(raw).length > 0) {
      const copy = cloneDraft(raw)
      if (copy.locale === undefined) copy.locale = contentLocale
      return copy
    }
    return emptyDraft(contentLocale)
  }

  const draft = ref(initialDraft()) as Ref<WorkbenchDraft>
  const draftRevision = ref(0)
  const plan = ref<CharacterPlan | null>(null) as Ref<CharacterPlan | null>
  const planStatus = ref<PlanStatus>('idle')
  const evaluation = ref<Evaluation | null>(null) as Ref<Evaluation | null>
  const evaluationStatus = ref<EvaluationStatus>('idle')
  const lastError = ref<WorkbenchFailure | null>(null) as Ref<WorkbenchFailure | null>
  const requiresReload = ref(false)
  const isRolling = ref(false)
  const lastCommit = ref<CommitResult | null>(null) as Ref<CommitResult | null>
  const commitStatus = ref<CommitStatus>('idle')
  const restored = ref(loaded.restored)
  const restoredFromLegacy = ref(loaded.restoredFromLegacy)
  const ui = ref<WorkbenchUiState>(storedUi ?? defaultUiState()) as Ref<WorkbenchUiState>

  const undoStack = shallowRef<WorkbenchDraft[]>([])
  const redoStack = shallowRef<WorkbenchDraft[]>([])
  const uiUndoStack = shallowRef<WorkbenchUiState[]>([])
  const uiRedoStack = shallowRef<WorkbenchUiState[]>([])

  const canUndoDraft = computed(() => undoStack.value.length > 0)
  const canRedoDraft = computed(() => redoStack.value.length > 0)
  const canUndoUi = computed(() => uiUndoStack.value.length > 0)
  const canRedoUi = computed(() => uiRedoStack.value.length > 0)
  const readiness = computed<Readiness | null>(() => evaluation.value?.readiness ?? null)
  const issues = computed<Issue[]>(() => evaluation.value?.issues ?? [])
  const abilityRequirement = computed<Requirement | null>(
    () => plan.value?.requirements.find((row) => row.kind === 'abilities') ?? null,
  )
  const personaRequirement = computed<Requirement | null>(
    () => plan.value?.requirements.find((row) => row.kind === 'persona') ?? null,
  )
  const abilityRollState = computed<AbilityRollState>(() => deriveAbilityRollState(draft.value))
  const currentPlanInputs = computed<PlanInputs>(() => planInputs(draft.value))

  let disposed = false
  let persistTimer: ReturnType<typeof setTimeout> | null = null
  let dirtyDraft = false
  let dirtyUi = false

  function flushPersistence(): void {
    if (persistTimer !== null) {
      clearTimeout(persistTimer)
      persistTimer = null
    }
    if (dirtyDraft) {
      saveDraft(storage, identity, cloneDraft(draft.value), now)
      dirtyDraft = false
    }
    if (dirtyUi) {
      const current = ui.value
      saveUiState(storage, identity, {
        depth: current.depth,
        page: current.page,
        overrides: { ...current.overrides },
      })
      dirtyUi = false
    }
  }

  function schedulePersistence(draftChanged: boolean, uiChanged: boolean): void {
    dirtyDraft = dirtyDraft || draftChanged
    dirtyUi = dirtyUi || uiChanged
    if (persistTimer !== null) return
    persistTimer = setTimeout(() => {
      persistTimer = null
      flushPersistence()
    }, debounceMs)
  }

  const requests = createRequestController({
    api,
    mode,
    target,
    targetLevel,
    draft,
    draftRevision,
    plan,
    planStatus,
    evaluation,
    evaluationStatus,
    lastError,
    requiresReload,
    debounceMs,
    isDisposed: () => disposed,
  })

  function applyDraft(next: WorkbenchDraft): void {
    draft.value = next
    draftRevision.value += 1
    if (evaluationStatus.value === 'fresh' || evaluationStatus.value === 'pending') {
      evaluationStatus.value = 'stale'
    }
    lastError.value = null
    requests.abortEvaluate()
    requests.scheduleEvaluate()
    schedulePersistence(true, false)
  }

  function commitDraft(next: WorkbenchDraft): void {
    const nextUndo = [...undoStack.value, cloneDraft(draft.value)]
    undoStack.value = nextUndo.length > DRAFT_HISTORY_LIMIT
      ? nextUndo.slice(nextUndo.length - DRAFT_HISTORY_LIMIT)
      : nextUndo
    redoStack.value = []
    applyDraft(next)
  }

  const roll = createRollController({
    api,
    draft,
    plan,
    abilityRequirement,
    abilityRollState,
    isRolling,
    lastError,
    isDisposed: () => disposed,
    commitDraft,
  })

  const commitAction = createCommitAction({
    api,
    mode,
    target,
    draft,
    draftRevision,
    plan,
    evaluation,
    evaluationStatus,
    requiresReload,
    lastCommit,
    commitStatus,
    lastError,
    now,
    isDisposed: () => disposed,
    handlePlanStale: requests.handlePlanStale,
  })

  function setDraftField(path: string, value: unknown): boolean {
    if (disposed) return false
    const oldValue = getDraftPath(draft.value, path)
    if (JSON.stringify(oldValue) === JSON.stringify(value)) return false
    commitDraft(setDraftPath(draft.value, path, value))
    return true
  }

  function patchDraft(patch: Record<string, unknown>, patchOptions: { recordHistory?: boolean } = {}): boolean {
    if (disposed) return false
    if (!isPlainObject(patch)) throw new Error('patchDraft expects an object')
    const next = cloneDraft(draft.value)
    let changed = false
    for (const [key, value] of Object.entries(patch)) {
      if (JSON.stringify(next[key]) === JSON.stringify(value)) continue
      changed = true
      if (value === undefined) delete next[key]
      else next[key] = cloneDraftValue(value)
    }
    if (!changed) return false
    if (patchOptions.recordHistory === false) applyDraft(next)
    else commitDraft(next)
    return true
  }

  function undoDraft(): boolean {
    if (disposed) return false
    const stack = undoStack.value
    if (!stack.length) return false
    const previous = stack[stack.length - 1]
    undoStack.value = stack.slice(0, -1)
    redoStack.value = [...redoStack.value, cloneDraft(draft.value)]
    applyDraft(cloneDraft(previous))
    return true
  }

  function redoDraft(): boolean {
    if (disposed) return false
    const stack = redoStack.value
    if (!stack.length) return false
    const next = stack[stack.length - 1]
    redoStack.value = stack.slice(0, -1)
    undoStack.value = [...undoStack.value, cloneDraft(draft.value)]
    applyDraft(cloneDraft(next))
    return true
  }

  function snapshotUi(value: WorkbenchUiState): WorkbenchUiState {
    return { depth: value.depth, page: value.page, overrides: { ...value.overrides } }
  }

  function applyUi(next: WorkbenchUiState, record: boolean): void {
    if (record) {
      const nextUndo = [...uiUndoStack.value, snapshotUi(ui.value)]
      uiUndoStack.value = nextUndo.length > UI_HISTORY_LIMIT
        ? nextUndo.slice(nextUndo.length - UI_HISTORY_LIMIT)
        : nextUndo
      uiRedoStack.value = []
    }
    ui.value = next
    schedulePersistence(false, true)
  }

  function setDepth(depth: DepthLayer): void {
    if (disposed || ui.value.depth === depth) return
    applyUi({ ...snapshotUi(ui.value), depth }, true)
  }

  function setPage(page: WorkbenchPage, pageOptions: { record?: boolean } = {}): boolean {
    if (disposed || !isWorkbenchPage(page)) return false
    if (ui.value.page === page) return true
    applyUi({ ...snapshotUi(ui.value), page }, pageOptions.record !== false)
    return true
  }

  function toggleOverride(requirementId: string, expanded: boolean): void {
    if (disposed || !requirementId) return
    if (ui.value.overrides[requirementId] === expanded) return
    applyUi({
      ...snapshotUi(ui.value),
      overrides: { ...ui.value.overrides, [requirementId]: expanded },
    }, true)
  }

  function clearOverride(requirementId: string): boolean {
    if (disposed) return false
    if (!Object.prototype.hasOwnProperty.call(ui.value.overrides, requirementId)) return false
    const overrides = { ...ui.value.overrides }
    delete overrides[requirementId]
    applyUi({ ...snapshotUi(ui.value), overrides }, true)
    return true
  }

  function followRequirement(requirement: Requirement): void {
    const page = pageForRequirement(requirement)
    if (page) setPage(page)
  }

  function followDraftField(path: string): void {
    const page = pageForDraftField(path)
    if (page) setPage(page)
  }

  function undoUi(): boolean {
    if (disposed) return false
    const stack = uiUndoStack.value
    if (!stack.length) return false
    const previous = stack[stack.length - 1]
    uiUndoStack.value = stack.slice(0, -1)
    uiRedoStack.value = [...uiRedoStack.value, snapshotUi(ui.value)]
    ui.value = snapshotUi(previous)
    schedulePersistence(false, true)
    return true
  }

  function redoUi(): boolean {
    if (disposed) return false
    const stack = uiRedoStack.value
    if (!stack.length) return false
    const next = stack[stack.length - 1]
    uiRedoStack.value = stack.slice(0, -1)
    uiUndoStack.value = [...uiUndoStack.value, snapshotUi(ui.value)]
    ui.value = snapshotUi(next)
    schedulePersistence(false, true)
    return true
  }

  function setPersonaField(field: PersonaSlotKey, text: string): boolean {
    if (!(PERSONA_FIELDS as readonly string[]).includes(field)) {
      throw new Error(`unknown persona field: ${String(field)}`)
    }
    return setDraftField(`persona.${field}`, text)
  }

  async function loadSheet(character: Record<string, unknown>): Promise<SheetResult> {
    return api.sheet(target ? { character, target } : { character })
  }

  function markSeen(characterId: string): void {
    markCharacterSeen(storage, characterId)
  }

  function isSeen(characterId: string): boolean {
    return isCharacterSeen(storage, characterId)
  }

  function loadSeenPages(characterId: string, revision: string): WorkbenchPage[] {
    return loadSeenPagesFromStorage(seenStorage, characterId, revision)
  }

  function markPageSeen(characterId: string, revision: string, page: WorkbenchPage): void {
    markPageSeenInStorage(seenStorage, characterId, revision, page)
  }

  function migrateLegacySeenPages(characterId: string, revision: string): void { migrateLegacySeenPagesInStorage(seenStorage, characterId, revision) }

  function dismissError(): void {
    lastError.value = null
  }

  async function flushScheduled(): Promise<void> {
    flushPersistence()
    await requests.flushScheduledEvaluate()
  }

  function dispose(): void {
    if (disposed) return
    flushPersistence()
    disposed = true
    requests.cancel()
  }

  return {
    ruleId,
    mode,
    contentLocale,
    target,
    draft,
    draftRevision,
    plan,
    planStatus,
    evaluation,
    evaluationStatus,
    lastError,
    requiresReload,
    isRolling,
    lastCommit,
    commitStatus,
    restored,
    restoredFromLegacy,
    ui,
    canUndoDraft,
    canRedoDraft,
    canUndoUi,
    canRedoUi,
    readiness,
    issues,
    abilityRequirement,
    personaRequirement,
    abilityRollState,
    currentPlanInputs,
    open: requests.refresh,
    refresh: requests.refresh,
    refreshPlan: requests.refreshPlan,
    requestEvaluate: requests.requestEvaluate,
    setDraftField,
    patchDraft,
    undoDraft,
    redoDraft,
    setDepth,
    setPage,
    followRequirement,
    followDraftField,
    toggleOverride,
    clearOverride,
    undoUi,
    redoUi,
    rollAbilities: roll.rollAbilities,
    assignAbilities: roll.assignAbilities,
    setBaseAbility: roll.setBaseAbility,
    assignRecommendedAbilities: roll.assignRecommendedAbilities,
    enterManualEntry: roll.enterManualEntry,
    abandonRollRecord: roll.abandonRollRecord,
    setPersonaField,
    commit: commitAction,
    loadSheet,
    markSeen,
    isSeen,
    loadSeenPages,
    markPageSeen,
    migrateLegacySeenPages,
    dismissError,
    flushPersistence,
    flushScheduled,
    dispose,
  }
}

export function useCharacterWorkbench(options: CharacterWorkbenchOptions): CharacterWorkbench {
  const store = createCharacterWorkbench(options)
  if (getCurrentInstance()) {
    onMounted(() => {
      void store.open()
    })
    onBeforeUnmount(() => {
      store.dispose()
    })
  }
  return store
}
