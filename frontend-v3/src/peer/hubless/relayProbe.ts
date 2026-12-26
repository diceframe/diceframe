import { MAX_RELAYS, normalizeRelayUrls } from '@/peer/hubless/inviteFormats'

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
  signal?: AbortSignal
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
  signal?: AbortSignal,
): Promise<{ okResults: RelayProbeResult[]; probed: number }> {
  if (!urls.length || needCount <= 0) return { okResults: [], probed: 0 }
  return new Promise((resolve) => {
    const okResults: RelayProbeResult[] = []
    let remaining = urls.length
    let done = false
    let graceTimer: ReturnType<typeof globalThis.setTimeout> | null = null
    const controller = new AbortController()

    const finish = () => {
      if (done) return
      done = true
      if (graceTimer !== null) {
        globalThis.clearTimeout(graceTimer)
        graceTimer = null
      }
      // Close any slower half-open probe sockets immediately once we have enough healthy relays.
      signal?.removeEventListener('abort', finish)
      controller.abort()
      resolve({ okResults, probed: urls.length })
    }

    if (signal?.aborted) {
      finish()
      return
    }
    signal?.addEventListener('abort', finish, { once: true })
    for (const url of urls) {
      void probeFn(url, timeoutMs, controller.signal)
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
  const { signal } = options
  signal?.throwIfAborted()
  const targetCount = Math.max(1, Math.min(MAX_RELAYS, options.targetCount ?? DEFAULT_RELAY_TARGET_COUNT))
  const batchSize = Math.max(targetCount, options.batchSize ?? DEFAULT_RELAY_PROBE_BATCH)
  const timeoutMs = Math.max(200, options.timeoutMs ?? DEFAULT_RELAY_PROBE_TIMEOUT_MS)
  const probeFn = options.probeFn ?? probeWebSocketRelay

  const pool = options.candidatePool?.length
    ? normalizeUrlList(options.candidatePool)
    : await loadDefaultNostrRelayPool()

  signal?.throwIfAborted()
  if (!pool.length) {
    return { relays: [], probed: 0, reachable: 0, rotated: Boolean(options.excludeRelays?.length) }
  }

  const excluded = new Set(normalizeUrlList(options.excludeRelays))
  const fresh = shuffleCopy(pool.filter(url => !excluded.has(url)))
  const fallbackExcluded = shuffleCopy(pool.filter(url => excluded.has(url)))
  const relays: string[] = []
  let totalProbed = 0
  let reachable = 0

  for (const candidates of [fresh, fallbackExcluded]) {
    const winners: RelayProbeResult[] = []
    const remaining = targetCount - relays.length
    for (let offset = 0; offset < candidates.length && winners.length < remaining; offset += batchSize) {
      const wave = candidates.slice(offset, offset + batchSize)
      const { okResults, probed } = await probeWave(wave, remaining - winners.length, timeoutMs, probeFn, signal)
      signal?.throwIfAborted()
      totalProbed += probed
      winners.push(...okResults)
    }
    reachable += winners.length
    winners.sort((a, b) => a.latencyMs - b.latencyMs)
    relays.push(...winners.slice(0, remaining).map(item => item.url))
    if (relays.length >= targetCount) break
  }

  return {
    relays,
    probed: totalProbed,
    reachable,
    rotated: excluded.size > 0,
  }
}
