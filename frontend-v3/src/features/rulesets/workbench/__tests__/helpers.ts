import { vi } from 'vitest'
import { WorkbenchRequestError, type WorkbenchApi } from '../api'
import { planInputs, type WorkbenchDraft } from '../draft'
import type { StorageLike } from '../storage'
import type { CharacterWorkbenchOptions } from '../workbenchTypes'
import type {
  AbilityRoll,
  AbilityRollDie,
  CharacterPlan,
  CommitRequest,
  CommitResult,
  EvaluateRequest,
  Evaluation,
  Issue,
  PlanMode,
  PlanRequest,
  Requirement,
  SheetResult,
} from '../types.gen'
import { createCharacterWorkbench } from '../workbench'

export const RULE = 'dnd2024_srd'

export const ABILITIES_PAYLOAD: Record<string, number> = {
  str: 15,
  dex: 14,
  con: 13,
  int: 12,
  wis: 10,
  cha: 8,
}

export interface MemoryStorage extends StorageLike {
  data: Map<string, string>
}

export function memoryStorage(): MemoryStorage {
  const data = new Map<string, string>()
  return {
    data,
    getItem: (key) => (data.has(key) ? data.get(key)! : null),
    setItem: (key, value) => {
      data.set(key, value)
    },
    removeItem: (key) => {
      data.delete(key)
    },
  }
}

const planIds = new Map<string, string>()

export function resetPlanIds(): void {
  planIds.clear()
}

export function planIdFor(inputs: Record<string, unknown>): string {
  const key = JSON.stringify(inputs)
  if (!planIds.has(key)) planIds.set(key, (planIds.size + 1).toString(16).padStart(64, '0'))
  return planIds.get(key)!
}

export function defaultRequirements(): Requirement[] {
  return [
    {
      id: 'abilities',
      kind: 'abilities',
      title: 'Abilities',
      required: true,
      min_selections: 0,
      default_layer: 'guided',
      abilities: {
        methods: [{ id: 'standard_array', automation_level: 'deterministic' }],
        recommended_values: { ...ABILITIES_PAYLOAD },
      },
    },
    {
      id: 'cantrips',
      kind: 'spell',
      title: 'Cantrips',
      required: true,
      default_layer: 'guided',
      min_selections: 0,
      options: [],
      payload: { draft_key: 'class_spell_choices.cantrip_refs' },
    },
    {
      id: 'persona',
      kind: 'persona',
      title: 'Persona',
      required: false,
      default_layer: 'guided',
      min_selections: 0,
      persona: {
        slots: [
          { key: 'flaws', label: 'Flaws', limit: 60 },
          { key: 'ideals', label: 'Ideals', limit: 60 },
        ],
        total_limit: 400,
        suggestions: [
          { slot: 'flaws', text: 'Reckless', source_ref: 'original:background:acolyte:suggested-characteristics' },
        ],
      },
    },
  ]
}

export function makePlan(over: Partial<CharacterPlan> = {}): CharacterPlan {
  return {
    plan_id: '0'.repeat(64),
    rule_id: RULE,
    mode: 'creation',
    target_level: 1,
    content_version: 'srd-5.2.1+r5',
    projection_revision: 'rev1',
    inputs: {},
    requirements: [],
    ...over,
  }
}

export function makeEvaluation(
  over: Partial<Evaluation> & { plan_id: string; draft_revision: number },
): Evaluation {
  return {
    rule_id: RULE,
    content_version: 'srd-5.2.1+r5',
    projection_revision: 'rev1',
    sheet: { sections: [] },
    issues: [],
    readiness: 'incomplete',
    ability_status: 'not_applicable',
    ...over,
  }
}

export function rollDie(total: number): AbilityRollDie {
  const third = Math.min(6, Math.max(2, total - 4))
  const second = Math.min(6, Math.max(2, total - third - 2))
  const first = total - second - third
  return { dice: [1, first, second, third], dropped: 1, total }
}

export function makeRoll(
  sequence = 1,
  values: number[] = [16, 14, 13, 12, 10, 8],
): AbilityRoll {
  return {
    mode: 'rolled',
    roll_id: `roll_${sequence.toString(16).padStart(16, '0')}`,
    formula: '4d6kh3',
    rolls: values.map(rollDie),
    values: [...values],
  }
}

export function rejection(
  code: string,
  extra: { httpStatus?: number; issues?: Issue[]; message?: string } = {},
): WorkbenchRequestError {
  return new WorkbenchRequestError({
    code,
    httpStatus: extra.httpStatus ?? 409,
    contractVersion: 1,
    issues: extra.issues ?? [],
    message: extra.message ?? code,
  })
}

export function makeCommitResult(req: CommitRequest, over: Partial<CommitResult> = {}): CommitResult {
  return {
    mode: 'creation',
    plan_id: req.plan_id,
    operation_id: req.operation_id,
    replayed: false,
    content_version: 'srd-5.2.1+r5',
    projection_revision: 'rev1',
    revision: null,
    character: {},
    sheet: { sections: [] },
    ...over,
  }
}

export interface HarnessOptions extends Partial<CharacterWorkbenchOptions> {
  planRequirements?: Requirement[]
  evalOver?: Partial<Evaluation>
}

export function harness(over: HarnessOptions = {}) {
  const { planRequirements, evalOver, ...storeOverrides } = over
  const storage = memoryStorage()
  const planCalls: PlanRequest[] = []
  const evalCalls: EvaluateRequest[] = []
  const requirements = planRequirements ?? defaultRequirements()
  const planFor = (draft: WorkbenchDraft, mode: PlanMode, targetLevel?: number | null): CharacterPlan => {
    const inputs = { ...planInputs(draft) } as Record<string, unknown>
    return makePlan({
      plan_id: planIdFor(inputs),
      mode,
      target_level: mode === 'creation' ? 1 : (targetLevel ?? 2),
      inputs,
      requirements,
    })
  }
  const rollResults: AbilityRoll[] = []
  let nextRoll = 1
  const api: WorkbenchApi = {
    plan: vi.fn(async (req: PlanRequest) => {
      planCalls.push(req)
      return planFor(req.draft, req.mode, req.target_level)
    }),
    evaluate: vi.fn(async (req: EvaluateRequest) => {
      evalCalls.push(req)
      return makeEvaluation({ plan_id: req.plan_id, draft_revision: req.draft_revision, ...evalOver })
    }),
    commit: vi.fn(async (req: CommitRequest): Promise<CommitResult> => makeCommitResult(req)),
    sheet: vi.fn(async (): Promise<SheetResult> => ({
      rule_id: RULE,
      content_version: 'srd-5.2.1+r5',
      projection_revision: 'rev1',
      ability_status: 'not_applicable',
      sheet: { sections: [] },
    })),
    roll: vi.fn(async () => rollResults.shift() ?? makeRoll(nextRoll++)),
  }
  const store = createCharacterWorkbench({
    ruleId: RULE,
    mode: 'creation',
    contentLocale: 'zh-CN',
    storage,
    api,
    ...storeOverrides,
  })
  return { store, api, storage, planCalls, evalCalls, planFor, rollResults, requirements }
}
