export type ViewVisibility = 'player' | 'gm' | 'owner'

export interface ViewDiagnostic {
  code: string
  detail?: string
  view_id?: string
  [key: string]: unknown
}

export interface ViewNode {
  component: string
  [key: string]: unknown
}

export interface ViewSurfaceProjection {
  surface: string
  view_id: string
  module_id?: string
  in_game_mounted?: boolean
  target?: { kind?: string; contribution_id?: string }
  root: ViewNode | null
  diagnostics?: ViewDiagnostic[]
}

export interface ViewProjectionResponse {
  ok: boolean
  module_id?: string
  game_key?: string
  viewer_role?: string
  language?: string
  surfaces?: ViewSurfaceProjection[]
  diagnostics?: ViewDiagnostic[]
  error_code?: string
  error?: string
}

export interface ViewActionBinding {
  type: string
  action?: string
  name?: string
  params?: Record<string, unknown>
  arguments?: Record<string, unknown>
}

export interface ViewLegacyAction {
  name: string
  arguments: Record<string, unknown>
}

export type ViewActionPayload = ViewActionBinding | ViewLegacyAction

export interface CreatorDraftPreviewRecord {
  target_kind: string
  kind: string
  record_id: string
  title: string
  contribution_id?: string
  source_path?: string
}

export type CreatorPackageCheckStatus = 'passed' | 'failed' | 'unchecked'

export interface CreatorDraftSummary {
  id?: string
  name?: string
  version?: string
  description?: string
  plugin_type?: string
  content_profile?: string
  content_delivery_mode?: string
  supported_locales?: string[]
  resource_counts?: Record<string, number>
  readme?: string
}

export interface CreatorDraftViewsResponse extends ViewProjectionResponse {
  project_id?: string
  revision?: number
  digest?: string
  has_views?: boolean
  selected_target?: { target_kind?: string; target_id?: string } | null
  records?: CreatorDraftPreviewRecord[]
  errors?: string[]
  project_check?: { ok?: boolean; errors?: string[] }
  package_check?: { ok?: boolean; errors?: string[] } | null
  package_check_status?: CreatorPackageCheckStatus
  preview?: CreatorDraftSummary | null
}
