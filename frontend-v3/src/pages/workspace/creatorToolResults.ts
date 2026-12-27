export const CREATOR_MUTATION_TOOLS = new Set([
  'creator_project_update', 'creator_project_patch_file',
  'creator_manuscript_create', 'creator_manuscript_patch', 'creator_project_undo',
])

export interface CreatorFileChange {
  tool: string
  paths: string[]
  revision?: number
}

export interface CreatorValidation {
  revision: number
  ok: boolean
  errors?: unknown[]
}

type Row = Record<string, unknown>
function record(value: unknown): Row | undefined {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Row : undefined
}

// Automatic tool_result wraps a confirmation receipt. Manual confirm_result
// already is the receipt. A partial batch can contain successful writes.
export function creatorResult(tool: string, payload: Row) {
  const receipt = record(payload.result)
  const result = record(receipt?.result) ?? receipt
  const ok = payload.ok !== false && receipt?.ok !== false && result?.ok !== false
  const error = [payload.error, receipt?.error, result?.error].find(e => typeof e === 'string')
  const project = record(result?.project)
  // Do not persist a whole project snapshot for every edit in localStorage.
  const summary = project?.files && result
    ? { ...result, project: { id: project.id, revision: project.revision, name: project.name } }
    : result
  return { tool, ok, error, result: summary }
}

export function extractCreatorFileChanges(payload: Row): CreatorFileChange | null {
  const tool = String(payload.tool || '')
  const { result, ok } = creatorResult(tool, payload)
  return ok && result ? fileChange(tool, result) : null
}

function fileChange(tool: string, result: Row): CreatorFileChange | null {
  if (!CREATOR_MUTATION_TOOLS.has(tool)) return null
  const paths = new Set<string>()
  for (const path of [...(Array.isArray(result.changed) ? result.changed : []), result.path]) {
    if (typeof path === 'string' && path.trim()) paths.add(path.trim())
  }
  const revision = result.revision ?? record(result.project)?.revision
  if (!paths.size && typeof revision !== 'number') return null
  return { tool, paths: [...paths], revision: typeof revision === 'number' ? revision : undefined }
}

export function applyCreatorResult(
  projectId: string, receipt: ReturnType<typeof creatorResult>,
  onChange?: (change: CreatorFileChange) => void,
  onValidation?: (check: CreatorValidation) => void,
) {
  const { tool, result, ok } = receipt
  if (!result) return
  if (tool === '__batch__' && Array.isArray(result.results)) {
    for (const item of result.results) {
      const entry = record(item)
      if (entry && typeof entry.tool === 'string' && entry.tool !== '__batch__') {
        applyCreatorResult(projectId, creatorResult(entry.tool, entry), onChange, onValidation)
      }
    }
    return
  }
  const project = record(result.project)
  if ((result.project_id ?? project?.id) !== projectId) return
  const change = ok ? fileChange(tool, result) : null
  if (change) onChange?.(change)
  const check = tool === 'creator_project_validate' ? result : change && record(result.auto_validation)
  const revision = result.revision ?? project?.revision
  if (check && typeof check.ok === 'boolean' && typeof revision === 'number') {
    onValidation?.({ revision, ok: ok && check.ok, errors: Array.isArray(check.errors) ? check.errors : [] })
  }
}

export interface CopilotStatusMeta {
  labelKey: string
  tone: 'accent' | 'warning' | 'danger' | 'success' | 'muted'
}

export function resolveCopilotStatusMeta(
  status: string | undefined,
  hasPendingApproval: boolean,
  busy: boolean,
): CopilotStatusMeta | null {
  if (busy || status === 'running') {
    return { labelKey: 'creatorAiStatusContinuing', tone: 'accent' }
  }
  if (hasPendingApproval || status === 'approval_required') {
    return { labelKey: 'creatorAiStatusAwaitingApproval', tone: 'accent' }
  }
  if (status === 'saved_validation_failed') {
    return { labelKey: 'creatorAiStatusSavedValidationFailed', tone: 'danger' }
  }
  if (status === 'waiting_input' || status === 'paused' || status === 'budget_reached') {
    return { labelKey: 'creatorAiStatusWaitingInput', tone: 'warning' }
  }
  if (status === 'unverified') {
    return { labelKey: 'creatorAiStatusUnverified', tone: 'warning' }
  }
  if (status === 'completed') {
    return { labelKey: 'creatorAiStatusCompleted', tone: 'success' }
  }
  return null
}
