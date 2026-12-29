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
