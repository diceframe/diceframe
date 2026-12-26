import { api } from '@/api/client'

export function rollRoundChecks(gameKey: string, token: string) {
  return api<Record<string, unknown>>(`/games/${encodeURIComponent(gameKey)}/advance`, {
    method: 'POST',
    body: JSON.stringify({ roll_token: token }),
  })
}
