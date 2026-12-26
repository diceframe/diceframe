import {
  encodeHublessInvite,
  MAX_RELAYS,
  normalizeRelayUrls,
  randomToken,
  type EncodedHublessInvite,
} from '@/peer/hubless/inviteFormats'
import type { PeerInviteTarget } from '@/peer/inviteCode'

export const DEFAULT_RELAY_TARGET_COUNT = 5
export const DEFAULT_RELAY_PROBE_BATCH = 12
export const DEFAULT_RELAY_PROBE_TIMEOUT_MS = 2_400
const EARLY_SETTLE_GRACE_MS = 180

export interface RelayProbeResult {
  url: string
  ok: boolean
  latencyMs: number
}

export interface RelaySelectionResult {
  relays: string[]
  probed: number
  reachable: number
  rotated: boolean
}

export type RelayProbeFn = (
  url: string,
  timeoutMs: number,
  signal?: AbortSignal,
) => Promise<RelayProbeResult>

export interface SelectHealthyRelaysOptions {
  candidatePool?: readonly string[]
  excludeRelays?: readonly string[]
  targetCount?: number
  batchSize?: number
  timeoutMs?: number
  probeFn?: RelayProbeFn
}

export async function loadDefaultNostrRelayPool(): Promise<string[]> {
  const mod = await import('trystero')
  const raw = Array.isArray(mod.defaultRelayUrls) ? mod.defaultRelayUrls : []
  const out: string[] = []
  for (const item of raw) {
    try {
      const clean = normalizeRelayUrls(item)[0]
      if (clean && !out.includes(clean)) out.push(clean)
    } catch {
      // Ignore malformed entries from upstream defaults.
    }
  }
  return out
}

function shuffleCopy<T>(items: readonly T[]): T[] {
  const copy = [...items]
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1))
    const tmp = copy[i]!
    copy[i] = copy[j]!
    copy[j] = tmp
  }
  return copy
}

export function probeWebSocketRelay(
  url: string,
  timeoutMs = DEFAULT_RELAY_PROBE_TIMEOUT_MS,
  signal?: AbortSignal,
): Promise<RelayProbeResult> {
  if (typeof WebSocket !== 'function' || signal?.aborted) {
    return Promise.resolve({ url, ok: false, latencyMs: timeoutMs })
  }
  const startedAt = typeof performance !== 'undefined' ? performance.now() : Date.now()
  return new Promise<RelayProbeResult>((resolve) => {
    let settled = false
    let socket: WebSocket | null = null

    const onAbort = () => finish(false)
    const finish = (ok: boolean) => {
      if (settled) return
      settled = true
      globalThis.clearTimeout(timer)
      signal?.removeEventListener('abort', onAbort)
      const now = typeof performance !== 'undefined' ? performance.now() : Date.now()
      if (socket) {
        socket.onopen = null
        socket.onerror = null
        socket.onclose = null
        try {
          socket.close()
        } catch {
          // Ignore close failures on half-open probe sockets.
        }
        socket = null
      }
      resolve({ url, ok, latencyMs: Math.max(1, Math.round(now - startedAt)) })
    }

    signal?.addEventListener('abort', onAbort, { once: true })
    const timer = globalThis.setTimeout(() => finish(false), Math.max(200, timeoutMs))
    try {
      socket = new WebSocket(url)
      socket.onopen = () => finish(true)
      socket.onerror = () => finish(false)
      socket.onclose = () => finish(false)
    } catch {
      finish(false)
    }
  })
}

async function probeWave(
  urls: readonly string[],
  needCount: number,
  timeoutMs: number,
  probeFn: RelayProbeFn,
): Promise<{ okResults: RelayProbeResult[]; probed: number }> {
  if (!urls.length || needCount <= 0) return { okResults: [], probed: 0 }
  return new Promise((resolve) => {
    const okResults: RelayProbeResult[] = []
    let remaining = urls.length
    let done = false
    let graceTimer: ReturnType<typeof globalThis.setTimeout> | null = null
    const controller = typeof AbortController === 'function' ? new AbortController() : null

    const finish = () => {
      if (done) return
      done = true
      if (graceTimer !== null) {
        globalThis.clearTimeout(graceTimer)
        graceTimer = null
      }
      // Close any slower half-open probe sockets immediately once we have enough healthy relays.
      controller?.abort()
      resolve({ okResults, probed: urls.length })
    }

    for (const url of urls) {
      void probeFn(url, timeoutMs, controller?.signal)
        .catch((): RelayProbeResult => ({ url, ok: false, latencyMs: timeoutMs }))
        .then((res) => {
          if (done) return
          if (res.ok) okResults.push(res)
          remaining -= 1
          if (remaining <= 0) {
            finish()
            return
          }
          if (okResults.length >= needCount && graceTimer === null) {
            graceTimer = globalThis.setTimeout(finish, EARLY_SETTLE_GRACE_MS)
          }
        })
    }
  })
}

function normalizeUrlList(urls: readonly string[] | undefined): string[] {
  if (!urls?.length) return []
  const out: string[] = []
  for (const item of urls) {
    try {
      const clean = normalizeRelayUrls(item)[0]
      if (clean && !out.includes(clean)) out.push(clean)
    } catch {
      const trimmed = String(item || '').trim()
      if (trimmed && !out.includes(trimmed)) out.push(trimmed)
    }
  }
  return out
}

/**
 * Probe public Nostr relays in parallel waves and pick the fastest reachable set.
 *
 * - Never runs at startup; called only when a host explicitly starts an auto
 *   direct-connect room without custom relays.
 * - Excludes previously tried relays first when rotating so retrying actually
 *   explores fresh relays across the full 31-relay pool.
 */
export async function selectHealthyRelays(
  options: SelectHealthyRelaysOptions = {},
): Promise<RelaySelectionResult> {
  const targetCount = Math.max(1, Math.min(MAX_RELAYS, options.targetCount ?? DEFAULT_RELAY_TARGET_COUNT))
  const batchSize = Math.max(targetCount, options.batchSize ?? DEFAULT_RELAY_PROBE_BATCH)
  const timeoutMs = Math.max(200, options.timeoutMs ?? DEFAULT_RELAY_PROBE_TIMEOUT_MS)
  const probeFn = options.probeFn ?? probeWebSocketRelay

  const pool = options.candidatePool?.length
    ? normalizeUrlList(options.candidatePool)
    : await loadDefaultNostrRelayPool()

  if (!pool.length) {
    return { relays: [], probed: 0, reachable: 0, rotated: Boolean(options.excludeRelays?.length) }
  }

  const excluded = new Set(normalizeUrlList(options.excludeRelays))
  const fresh = shuffleCopy(pool.filter(url => !excluded.has(url)))
  const fallbackExcluded = shuffleCopy(pool.filter(url => excluded.has(url)))
  const orderedCandidates = [...fresh, ...fallbackExcluded]

  const winners: RelayProbeResult[] = []
  let totalProbed = 0

  for (let offset = 0; offset < orderedCandidates.length && winners.length < targetCount; offset += batchSize) {
    const wave = orderedCandidates.slice(offset, offset + batchSize)
    const need = targetCount - winners.length
    const { okResults, probed } = await probeWave(wave, need, timeoutMs, probeFn)
    totalProbed += probed
    winners.push(...okResults)
  }

  winners.sort((a, b) => a.latencyMs - b.latencyMs)
  const relays = winners.slice(0, targetCount).map(item => item.url)

  return {
    relays,
    probed: totalProbed,
    reachable: winners.length,
    rotated: excluded.size > 0,
  }
}

export interface PreparedHublessHostPlan {
  roomId: string
  roomSecret: string
  hostPeerId: string
  guestPeerIds: string[]
  guestActorIds: Record<string, string>
  seatProofs: Record<string, string>
  invites: EncodedHublessInvite[]
  resolvedRelays?: string[]
  selectionMode: 'auto' | 'custom' | 'default'
}

export async function prepareHublessHostPlan(params: {
  gameKey: string
  gameTitle?: string
  targets: readonly PeerInviteTarget[]
  stunUrls: readonly string[]
  ttlMs: number
  relayUrls?: readonly string[]
  excludeRelays?: readonly string[]
  experimentalScale?: boolean
  shouldProbe: boolean
  relayProber?: (options: SelectHealthyRelaysOptions) => Promise<RelaySelectionResult>
}): Promise<PreparedHublessHostPlan> {
  let resolvedRelays: string[] | undefined = params.relayUrls?.length ? [...params.relayUrls] : undefined
  let selectionMode: 'auto' | 'custom' | 'default' = resolvedRelays?.length ? 'custom' : 'default'

  if (!resolvedRelays?.length && params.shouldProbe) {
    const prober = params.relayProber ?? selectHealthyRelays
    const selected = await prober({ excludeRelays: params.excludeRelays })
    if (!selected.relays.length) throw new Error('all_relays_unreachable')
    resolvedRelays = [...selected.relays]
    selectionMode = 'auto'
  }

  const roomId = randomToken(18)
  const roomSecret = randomToken(24)
  const hostPeerId = `h_${randomToken(12)}`
  const expiresAt = new Date(Date.now() + params.ttlMs).toISOString()
  const guestPeerIds: string[] = []
  const guestActorIds: Record<string, string> = {}
  const seatProofs: Record<string, string> = {}
  const invites: EncodedHublessInvite[] = []

  for (const target of params.targets) {
    const peerId = `p_${randomToken(12)}`
    const seatProof = randomToken(18)
    guestPeerIds.push(peerId)
    seatProofs[peerId] = seatProof
    if (target.actorId) guestActorIds[peerId] = target.actorId
    const inviteCode = encodeHublessInvite({
      version: 1,
      mode: 'nostr',
      roomId,
      roomSecret,
      peerId,
      hostPeerId,
      seatProof,
      gameKey: params.gameKey,
      gameTitle: params.gameTitle,
      actorId: target.actorId,
      actorName: target.actorName,
      expiresAt,
      stunUrls: [...params.stunUrls],
      relays: resolvedRelays ? [...resolvedRelays] : undefined,
      experimentalScale: params.experimentalScale,
    })
    invites.push({ peerId, seatProof, inviteCode, actorId: target.actorId, actorName: target.actorName, expiresAt })
  }

  return {
    roomId,
    roomSecret,
    hostPeerId,
    guestPeerIds,
    guestActorIds,
    seatProofs,
    invites,
    resolvedRelays,
    selectionMode,
  }
}
