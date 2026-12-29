import { api } from '@/api/client'
import type { CreatorDraftViewsResponse, ViewProjectionResponse } from './types'

export interface ViewProjectionQuery {
  surface?: string
  targetKind?: string
  targetId?: string
  language?: string
}

export interface CreatorDraftViewsQuery extends ViewProjectionQuery {
  expectedRevision?: number
  viewerRole?: 'owner' | 'gm' | 'player'
}

function buildQuery(params: CreatorDraftViewsQuery): string {
  const sp = new URLSearchParams()
  if (typeof params.expectedRevision === 'number') {
    sp.set('expected_revision', String(params.expectedRevision))
  }
  if (params.surface) sp.set('surface', params.surface)
  if (params.targetKind) sp.set('target_kind', params.targetKind)
  if (params.targetId) sp.set('target_id', params.targetId)
  if (params.language) sp.set('language', params.language)
  if (params.viewerRole) sp.set('viewer_role', params.viewerRole)
  const qs = sp.toString()
  return qs ? `?${qs}` : ''
}

export const viewsApi = {
  moduleViews: (moduleId: string, params: ViewProjectionQuery = {}) => {
    const qs = buildQuery(params)
    return api<ViewProjectionResponse>(`/modules/${encodeURIComponent(moduleId)}/views${qs}`)
  },
  gameViews: (gameKey: string, params: ViewProjectionQuery = {}) => {
    const qs = buildQuery(params)
    return api<ViewProjectionResponse>(`/games/${encodeURIComponent(gameKey)}/views${qs}`)
  },
  creatorDraftViews: (
    projectId: string,
    params: CreatorDraftViewsQuery = {},
    options: { signal?: AbortSignal } = {},
  ) => {
    const qs = buildQuery(params)
    return api<CreatorDraftViewsResponse>(
      `/creator/projects/${encodeURIComponent(projectId)}/views${qs}`,
      options.signal ? { signal: options.signal } : {},
    )
  },
}
