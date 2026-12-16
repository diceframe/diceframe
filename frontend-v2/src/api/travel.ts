import { api } from './client'
import type { TravelMutation, TravelOptions } from './types'

/**
 * Journeys are asked for, not taken.
 *
 * The read-only call costs every reachable place; the write call only files a
 * request, because a walk spends the whole party's clock and one seat cannot
 * spend it for everyone. The GM's own request is the verdict, so the same
 * endpoint executes it.
 */

function travelPath(gameKey: string, action: string): string {
  return `/games/${encodeURIComponent(gameKey)}/travel/${action}`
}

function scenePath(gameKey: string, action: string): string {
  return `/games/${encodeURIComponent(gameKey)}/scene/${action}`
}

export function travelOptions(
  gameKey: string,
  params: { transport?: string; pace?: string } = {},
): Promise<TravelOptions> {
  const query = new URLSearchParams()
  if (params.transport) query.set('transport', params.transport)
  if (params.pace) query.set('pace', params.pace)
  const suffix = query.toString() ? `?${query.toString()}` : ''
  return api<TravelOptions>(`${travelPath(gameKey, 'options')}${suffix}`)
}

export function requestTravel(
  gameKey: string,
  body: {
    destination: string
    transport?: string
    pace?: string
    operation_id?: string
    /** GM only: which seat is walking. Omitted means the GM's own. */
    actor_id?: string
  },
): Promise<TravelMutation> {
  return api<TravelMutation>(travelPath(gameKey, 'request'), {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function decideTravel(
  gameKey: string,
  body: { request_id: string; approve: boolean; reason?: string },
): Promise<TravelMutation> {
  return api<TravelMutation>(travelPath(gameKey, 'decide'), {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

/**
 * GM explicit resume of a halted journey: closes the open scene, settles its
 * cost, and walks the rest of the road (optionally to a new destination).
 */
export function resumeTravel(
  gameKey: string,
  body: { destination?: string; actor_id?: string } = {},
): Promise<TravelMutation> {
  return api<TravelMutation>(travelPath(gameKey, 'resume'), {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

/**
 * Human GM only: mark an open random scene as no longer standing. Nothing that
 * already happened is rewound; the occurrence stays in the ledger.
 */
export function revokeScene(
  gameKey: string,
  body: { occurrence_id: string; reason?: string },
): Promise<TravelMutation> {
  return api<TravelMutation>(scenePath(gameKey, 'revoke'), {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

/**
 * Human GM only: close the open random scene and roll a fresh row from the
 * same table (excluding the current row). The roll is recorded in the event,
 * so a replay never rolls again.
 */
export function replaceScene(
  gameKey: string,
  body: { occurrence_id: string; reason?: string },
): Promise<TravelMutation> {
  return api<TravelMutation>(scenePath(gameKey, 'replace'), {
    method: 'POST',
    body: JSON.stringify(body),
  })
}
