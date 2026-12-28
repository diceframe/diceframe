import { api } from '../client'
import type { PlayViewerQuery } from './games'

export interface InteractivePuzzleView {
  puzzle_id: string
  kind: 'code_lock' | 'ordering' | 'matching' | 'clue_synthesis'
  title: string
  prompt: string
  options: string[]
  max_attempts: number
  attempts_used: number
  status: 'active' | 'solved' | 'locked'
  solved_by: string
}

export interface PuzzleAttemptResult {
  ok: boolean
  solved: boolean
  already_solved?: boolean
  status?: string
  attempts_used?: number
  attempts_remaining?: number | null
  reward_granted?: boolean
  reason?: string
}

export interface PersonalEpilogueDossier {
  schema_version: number
  generated_at: string
  viewer_uid: string
  character_id: string
  character_name: string
  status_summary: {
    hp?: number
    max_hp?: number
    sanity?: number
    max_sanity?: number
    madness_state: string
    permanent_insanity: boolean
    deceased: boolean
  }
  discovered_evidence: Array<{
    item_id: string
    title: string
    source_location: string
    source_round: number
    facets: Array<{ facet_id: string; label: string; text: string; acquisition_mode: string }>
    private_notes: string[]
  }>
  perception_memories: Array<{
    overlay_id: string
    round: number
    kind: string
    text: string
  }>
  solved_puzzles: Array<{ puzzle_id: string; title: string; kind: string }>
  remote_messages_count: number
}

function withViewer(path: string, viewer?: PlayViewerQuery): string {
  if (!viewer) return path
  const sp = new URLSearchParams()
  if (viewer.user) sp.set('user', viewer.user)
  if (viewer.share) sp.set('share', viewer.share)
  if (viewer.delegate) sp.set('delegate', '1')
  const qs = sp.toString()
  return qs ? `${path}${path.includes('?') ? '&' : '?'}${qs}` : path
}

export const stageDApi = {
  getPuzzles: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; puzzles: InteractivePuzzleView[] }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/puzzles`, viewer),
    ),

  attemptPuzzle: (gameKey: string, puzzleId: string, answer: unknown, viewer?: PlayViewerQuery) =>
    api<PuzzleAttemptResult>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/puzzles/${encodeURIComponent(puzzleId)}/attempt`, viewer),
      { method: 'POST', body: JSON.stringify({ answer }) },
    ),

  getPersonalEpilogue: (gameKey: string, viewer?: PlayViewerQuery) =>
    api<{ ok: boolean; epilogue: PersonalEpilogueDossier }>(
      withViewer(`/games/${encodeURIComponent(gameKey)}/epilogue`, viewer),
    ),
}
