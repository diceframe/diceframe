const URL_SCHEME_RE = /^[a-z][a-z0-9+.-]*:\/\//i
const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '::1', '[::1]'])

export function currentOrigin(): string {
  return typeof window === 'undefined' ? 'http://localhost' : window.location.origin
}

export function isLoopbackUrl(value: string): boolean {
  try {
    return LOOPBACK_HOSTS.has(new URL(value).hostname.toLowerCase())
  } catch {
    return false
  }
}

export function withHost(base: string, host: string): string {
  const bare = String(host || '').trim()
  if (!bare) return ''
  const literal = bare.includes(':') && !bare.startsWith('[') ? `[${bare}]` : bare
  try {
    const parsed = new URL(base)
    const port = parsed.port ? `:${parsed.port}` : ''
    return `${parsed.protocol}//${literal}${port}${parsed.pathname.replace(/\/+$/, '')}`
  } catch {
    return ''
  }
}

export function normalizePublicBaseUrl(value?: string): string {
  const raw = String(value || '').trim()
  if (!raw) return currentOrigin()

  const candidate = URL_SCHEME_RE.test(raw) ? raw : `http://${raw}`
  try {
    const parsed = new URL(candidate)
    const path = parsed.pathname.replace(/\/+$/, '')
    return `${parsed.origin}${path}`
  } catch {
    return currentOrigin()
  }
}

/**
 * Build a player join link. Always includes `share=1`.
 * Takeover links carry the per-seat credential in the hash route (`seat`),
 * never the public uid.
 */
export function buildJoinLink(
  gameKey: string,
  publicBaseUrl?: string,
  seatToken?: string,
  backendUrl?: string,
): string {
  const base = normalizePublicBaseUrl(publicBaseUrl).replace(/\/+$/, '')
  const url = new URL(`${base}/`)
  const params = new URLSearchParams({ game: gameKey, share: '1' })
  if (seatToken) params.set('seat', seatToken)
  const server = normalizePublicBaseUrl(backendUrl)
  if (backendUrl && server) params.set('server', server)
  url.hash = `/join?${params.toString()}`
  return url.toString()
}

/**
 * Native DiceFrame mobile app QR pairing payload:
 * `diceframe://pair?s=<normalizedBackendUrl>&c=<code>`
 * Mirrors frontend-v2/src/utils/shareLink.ts and src/webui/pairing.py.
 */
export function buildPairingPayload(backendUrl: string, code: string): string {
  const params = new URLSearchParams({ s: normalizePublicBaseUrl(backendUrl), c: code })
  return `diceframe://pair?${params.toString()}`
}
