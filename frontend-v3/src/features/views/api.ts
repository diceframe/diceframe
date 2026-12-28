import { api } from '@/api/client'
import type { ViewProjectionResponse } from './types'

export interface ViewProjectionQuery {
  surface?: string
  targetKind?: string
  targetId?: string
  language?: string
}

function buildQuery(params: ViewProjectionQuery): string {
  const sp = new URLSearchParams()
  if (params.surface) sp.set('surface', params.surface)
  if (params.targetKind) sp.set('target_kind', params.targetKind)
  if (params.targetId) sp.set('target_id', params.targetId)
  if (params.language) sp.set('language', params.language)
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
}
