import { api, apiBlob } from '@/api/client'

export type ModuleCapability = 'adventure' | 'rules' | 'ui' | 'materials'

export interface ModuleBoundGame {
  game_key: string
  adventure_id: string
  run_id: string
}

export interface ModuleActionGuard {
  allowed: boolean
  reason: string
  games: ModuleBoundGame[]
}

export interface ModuleSummary {
  id: string
  name: string
  version: string
  content_profile?: string
  content_delivery_mode?: string
  is_module?: boolean
  status?: string
  enabled?: boolean
  adventure_count?: number | null
  content_counts?: Record<string, number> | null
  lorebook_count?: number
  cover?: string
  description?: string
  author?: string
  capabilities?: ModuleCapability[]
  required_runtimes?: Array<{ id: string; minimum_version: number }>
}

export interface ModuleDetail extends ModuleSummary {
  content?: Record<string, Array<{ key: string; title: string; description: string }>>
  adventures?: Array<{ adventure_id: string; version?: string; format?: string; directory_id?: string; name?: string; summary?: string }>
  lorebooks?: Array<{ id: string; name: string; description?: string; language?: string; enabled?: boolean; key?: string; entry_count?: number | null }>
  bound_games?: ModuleBoundGame[]
  actions?: Record<string, ModuleActionGuard>
}

export interface ModuleLocalCompatibility {
  status: 'compatible' | 'incompatible' | 'system_agnostic' | 'unknown'
  missing_runtimes?: string[]
  incompatible_runtimes?: Array<{
    id: string
    installed_version: number
    minimum_version: number
    maximum_version?: number
  }>
}

export interface ModuleMarketItem {
  id: string
  source_id?: string
  source_key?: string
  name: string
  version: string
  latest_version?: string
  published_at?: string
  description: string
  content_profile?: string
  adventure_count?: number
  capabilities?: ModuleCapability[]
  ruleset_targets?: string[]
  ruleset_declared?: boolean
  system_agnostic?: boolean
  ruleset_requirements?: Array<{ id: string; minimum_version: number; maximum_version?: number }>
  local_compatibility?: ModuleLocalCompatibility
  languages?: string[]
  tags?: string[]
  trust_level?: string
  cover_sha256?: string
  cover_lookup?: boolean
  cover_kind?: string
  source_conflict?: boolean
  repository_url?: string
  release_url?: string
  homepage?: string
  stars?: number
  author?: string
  stats?: { downloads_total?: number; rating_average?: number; likes?: number }
  installed?: boolean
  installed_version?: string
  update_available?: boolean
  installable?: boolean
  verification_error?: string
  needs_core_update?: boolean
}

export interface ForkDraft {
  selector: unknown
  source_digest: string
  package_digest: string
  copy_id: string
  language: string
  payload: Record<string, unknown>
}

export interface ForkReview {
  ok: boolean
  draft: ForkDraft
  target: string
  blockers: string[]
  plan_digest: string
  commit_plan: Record<string, unknown>
  error?: string
}

export const modulesFeatureApi = {
  list: () => api<{ ok?: boolean; modules: ModuleSummary[] }>('/modules'),
  detail: (moduleId: string) => api<{ ok?: boolean; module?: ModuleDetail }>(`/modules/${encodeURIComponent(moduleId)}`),
  compatibility: (moduleId: string) =>
    api<{ ok?: boolean; blockers?: string[]; warnings?: string[] }>(`/modules/${encodeURIComponent(moduleId)}/compatibility`),
  usages: (moduleId: string) =>
    api<{ ok?: boolean; usages?: Array<{ adventure_id: string; games: Array<{ game_key: string; run_id: string }> }>; total_games?: number }>(
      `/modules/${encodeURIComponent(moduleId)}/usages`,
    ),
  lorebookContent: (moduleId: string, key: string) =>
    api<{
      ok?: boolean
      entries?: Array<Record<string, unknown>>
      name?: string
      hidden_count?: number
      hidden_entries?: number
      content?: { name?: string; entries?: Array<Record<string, unknown>>; hidden_entries?: number; hidden_count?: number }
    }>(
      `/modules/${encodeURIComponent(moduleId)}/content/lorebook/${encodeURIComponent(key)}`,
    ),
  previewImport: (form: FormData) =>
    api<{ ok?: boolean; blockers?: string[]; warnings?: string[] }>('/modules/import/preview', { method: 'POST', body: form }),
  importPackage: (form: FormData) =>
    api<{ ok?: boolean; id?: string; name?: string; enabled?: boolean; error?: string }>('/modules/import', { method: 'POST', body: form }),
  marketplace: (keyword = '', ruleset = 'all') => {
    const sp = new URLSearchParams()
    if (keyword.trim()) sp.set('keyword', keyword.trim())
    if (ruleset && ruleset !== 'all') sp.set('ruleset', ruleset)
    const qs = sp.toString()
    return api<{ ok?: boolean; modules?: ModuleMarketItem[]; items?: ModuleMarketItem[]; source?: Record<string, unknown> }>(
      `/modules/marketplace${qs ? `?${qs}` : ''}`,
    )
  },
  installMarket: (moduleId: string, overwrite = false) =>
    api<{ ok?: boolean; id?: string; enabled?: boolean; error?: string }>(`/modules/${encodeURIComponent(moduleId)}/install`, {
      method: 'POST',
      body: JSON.stringify({ overwrite }),
    }),
  update: (moduleId: string) =>
    api<{ ok?: boolean; up_to_date?: boolean; version?: string }>(`/plugins/${encodeURIComponent(moduleId)}/update`, { method: 'POST', body: '{}' }),
  enable: (moduleId: string, confirmSandbox = false) =>
    api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(moduleId)}/config`, {
      method: 'PUT',
      body: JSON.stringify({ enabled: true, ...(confirmSandbox ? { confirm_sandbox: true } : {}) }),
    }),
  disable: (moduleId: string) =>
    api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(moduleId)}/stop`, { method: 'POST', body: '{}' }),
  uninstall: (moduleId: string, deleteData = false) =>
    api<{ ok?: boolean }>(`/plugins/${encodeURIComponent(moduleId)}`, {
      method: 'DELETE',
      body: JSON.stringify({ delete_data: deleteData }),
    }),
  listResources: (moduleId: string) =>
    api<{ ok?: boolean; resources?: Array<Record<string, unknown>> }>(`/modules/${encodeURIComponent(moduleId)}/resources`),
  readResource: (moduleId: string, selector: unknown, language = '') =>
    api<{ ok?: boolean; content?: unknown; resource?: Record<string, unknown> }>(`/modules/${encodeURIComponent(moduleId)}/resources/read`, {
      method: 'POST',
      body: JSON.stringify({ selector, ...(language ? { language } : {}) }),
    }),
  forkPreview: (moduleId: string, selector: unknown, language = '') =>
    api<ForkReview>(`/modules/${encodeURIComponent(moduleId)}/resources/fork/preview`, {
      method: 'POST',
      body: JSON.stringify({ selector, ...(language ? { language } : {}) }),
    }),
  forkReview: (moduleId: string, draft: ForkDraft) =>
    api<ForkReview>(`/modules/${encodeURIComponent(moduleId)}/resources/fork/review`, {
      method: 'POST',
      body: JSON.stringify(draft),
    }),
  forkCommit: (moduleId: string, payload: Record<string, unknown>) =>
    api<{ ok?: boolean; target?: string; result?: Record<string, unknown>; error?: string }>(`/modules/${encodeURIComponent(moduleId)}/resources/fork/commit`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  externalModulePreview: (form: FormData) =>
    api<Record<string, unknown>>('/modules/external/preview', { method: 'POST', body: form }),
}

export interface ImporterIssue {
  code?: string
  severity?: string
  path?: string
  message?: string
  expected?: string
  actual?: string
  fix?: string
  [key: string]: unknown
}

export interface ImporterReport {
  module?: { title?: string; language?: string; version?: string }
  counts?: Record<string, number>
  doctor?: {
    ok?: boolean
    blockers?: number
    warnings?: number
    warning_codes?: string[]
    smoke?: { ok?: boolean; combat_encounters?: number; combat_settled?: number }
  }
  known_limitations?: string[]
  [key: string]: unknown
}

export interface ImporterJob {
  job_id: string
  status: 'queued' | 'running' | 'needs_fix' | 'succeeded' | 'failed' | string
  stage: string
  created_at: string
  updated_at: string
  blockers: number
  warnings: number
  codes: string[]
  issues: ImporterIssue[]
  report: ImporterReport | null
  package: { filename: string; bytes: number; sha256: string; plugin_id: string; version: string } | null
  error_code: string
  message: string
}

export const importerApi = {
  downloadSkill: () => apiBlob('/importer/skill.zip'),
  submitPlan: (form: FormData) =>
    api<{ ok?: boolean; job: ImporterJob }>('/importer/jobs', { method: 'POST', body: form }),
  job: (jobId: string) =>
    api<{ ok?: boolean; job: ImporterJob }>(`/importer/jobs/${encodeURIComponent(jobId)}`),
  packageBlob: (jobId: string) =>
    apiBlob(`/importer/jobs/${encodeURIComponent(jobId)}/package`),
}

export interface WorkbenchProfileSection {
  section_id: string
  title: string
  fields: string[]
}

export interface WorkbenchProfileDescriptor {
  runtime: string
  profile: string
  plan_versions: number[]
  label: string
  description: string
  status: string
  sections: WorkbenchProfileSection[]
}

export interface WorkbenchReviewSummary {
  ok: boolean
  blockers: number
  warnings: number
  stage: string
  codes: string[]
}

export interface WorkbenchDraft {
  draft_id: string
  runtime: string
  profile: string
  plan_version: number
  status: 'draft' | 'needs_fix' | 'reviewing' | 'ready' | string
  created_at: string
  updated_at: string
  revision: number
  interrupted: boolean
  base_digest: string
  review_plan_digest: string
  review: WorkbenchReviewSummary | null
  issues: ImporterIssue[]
  package: { filename: string; bytes: number; sha256: string; plugin_id: string; version: string } | null
  install: { ok: boolean; at: string; plugin_id: string; overwrite: boolean } | null
  report: ImporterReport | null
  plan?: Record<string, unknown>
}

export interface WorkbenchPatchOp {
  op: 'set' | 'delete' | 'append'
  path: Array<string | number>
  value?: unknown
}

const workbenchDraftPath = (draftId: string) => `/importer/workbench/drafts/${encodeURIComponent(draftId)}`

export const workbenchApi = {
  profiles: () => api<{ ok?: boolean; profiles: WorkbenchProfileDescriptor[] }>('/importer/profiles'),
  drafts: () => api<{ ok?: boolean; drafts: WorkbenchDraft[] }>('/importer/workbench/drafts'),
  draft: (draftId: string) => api<{ ok?: boolean; draft: WorkbenchDraft }>(workbenchDraftPath(draftId)),
  createFromTemplate: (input: { runtime: string; profile?: string; version?: number }) =>
    api<{ ok?: boolean; draft: WorkbenchDraft }>('/importer/workbench/drafts', {
      method: 'POST',
      body: JSON.stringify({ source: 'template', ...input }),
    }),
  createFromPlanFile: (file: File) => {
    const form = new FormData()
    form.append('plan', file)
    return api<{ ok?: boolean; draft: WorkbenchDraft }>('/importer/workbench/drafts', {
      method: 'POST',
      body: form,
    })
  },
  patch: (draftId: string, body: { base_digest: string; ops: WorkbenchPatchOp[] }) =>
    api<{ ok?: boolean; draft: WorkbenchDraft }>(`${workbenchDraftPath(draftId)}/patch`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  review: (draftId: string, body: { base_digest?: string; run_smoke?: boolean }) =>
    api<{ ok?: boolean; draft: WorkbenchDraft }>(`${workbenchDraftPath(draftId)}/review`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  install: (draftId: string, body: { overwrite?: boolean; base_digest?: string }) =>
    api<{ ok?: boolean; draft: WorkbenchDraft }>(`${workbenchDraftPath(draftId)}/install`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  packageBlob: (draftId: string) => apiBlob(`${workbenchDraftPath(draftId)}/package`),
}
