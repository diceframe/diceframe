import { api, apiBlob } from '@/api/client'

export type CreatorProjectSummary = {
  id: string
  name: string
  revision: number
  source?: Record<string, string>
  updated_at?: string
  file_count: number
}

export type CreatorProject = CreatorProjectSummary & {
  files: Record<string, string>
  digest: string
  /** Target revision for the latest writing run, or null when there is none. */
  undo?: { to_revision: number | null }
}

export type CreatorProjectsResponse = {
  ok: boolean
  projects: CreatorProjectSummary[]
  error?: string
}

export type CreatorDiagnostic = {
  code: string
  message: string
  hint?: string
  fix_action?: string
  target_path?: string
}

export type CreatorManuscriptReference = { path: string; kind: string; id: string }

export type CreatorStructureScene = {
  id: string; name: string; type: string; optional?: boolean
  transitions?: { to: string; choice_id?: string; choice_label?: string }[]
}
export type CreatorStructureChapter = { id: string; name: string; scenes: CreatorStructureScene[] }
export type CreatorAdventureStructure = {
  path: string; directory: string; title: string
  start_node_ids?: string[]; chapters: CreatorStructureChapter[]
}

export const creatorApi = {
  list: () => api<CreatorProjectsResponse>('/creator/projects'),
  create: (name: string, source?: Record<string, string>) => api<{ ok: boolean; project: CreatorProjectSummary }>('/creator/projects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, source }),
  }),
  read: (projectId: string) => api<{ ok: boolean; project: CreatorProject }>('/creator/projects/' + encodeURIComponent(projectId)),
  update: (projectId: string, body: { expected_revision: number; files?: Record<string, string>; remove?: string[]; name?: string }) =>
    api<{ ok: boolean; project: CreatorProject }>('/creator/projects/' + encodeURIComponent(projectId), {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  undo: (projectId: string, expectedRevision: number, toRevision?: number | null) =>
    api<{ ok: boolean; project: CreatorProject; undone_to?: number }>('/creator/projects/' + encodeURIComponent(projectId) + '/undo', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expected_revision: expectedRevision, to_revision: toRevision ?? null }),
    }),
  compile: (projectId: string) =>
    api<{ ok: boolean; references?: CreatorManuscriptReference[]; reference_counts?: Record<string, number>;
      structure?: CreatorAdventureStructure[]; errors?: string[]; warnings?: string[] }>('/creator/projects/' + encodeURIComponent(projectId) + '/compile', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    }),
  validate: (projectId: string) =>
    api<{ ok: boolean; errors?: string[]; revision?: number; digest?: string;
      package_check?: { ok: boolean; errors: string[] } | null;
      diagnostics?: CreatorDiagnostic[];
      installable?: boolean }>('/creator/projects/' + encodeURIComponent(projectId) + '/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    }),
  preview: (projectId: string) =>
    api<{ ok: boolean; preview?: Record<string, unknown>; errors?: string[]; revision?: number; digest?: string }>('/creator/projects/' + encodeURIComponent(projectId) + '/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    }),
  build: (projectId: string, expectedRevision: number) =>
    apiBlob('/creator/projects/' + encodeURIComponent(projectId) + '/build', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expected_revision: expectedRevision }),
    }),
  submission: (projectId: string, expectedRevision: number) =>
    api<{ ok: boolean; submission?: Record<string, unknown>; artifact_sha256?: string; filename?: string; error?: string }>('/creator/projects/' + encodeURIComponent(projectId) + '/submission', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expected_revision: expectedRevision }),
    }),
  install: (projectId: string, expectedRevision: number) =>
    api<{ ok: boolean; install?: { ok?: boolean; id?: string; version?: string; error?: string }; errors?: string[]; error?: string }>('/creator/projects/' + encodeURIComponent(projectId) + '/install', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expected_revision: expectedRevision }),
    }),
  playtest: (projectId: string, expectedRevision: number, ruleId = '', language = '') =>
    api<{
      ok: boolean
      game_key?: string
      module_id?: string
      adventure_id?: string
      error_code?: string
      error?: string
      errors?: string[]
    }>('/creator/projects/' + encodeURIComponent(projectId) + '/playtest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expected_revision: expectedRevision, rule_id: ruleId, language }),
    }),
  delete: (projectId: string) =>
    api<{ ok: boolean; deleted?: boolean }>('/creator/projects/' + encodeURIComponent(projectId), {
      method: 'DELETE',
    }),
}
