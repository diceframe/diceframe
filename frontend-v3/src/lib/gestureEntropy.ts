const MAX_SAMPLES = 8
const SAMPLE_BYTES = 3
const NONCE_BYTES = 8

export type GestureEntropySource = 'gesture' | 'timing'

export interface GestureEntropy {
  entropy: string
  entropySource: GestureEntropySource
}

let samples: number[] = []
let last: { x: number; y: number; t: number } | null = null
let nonce: Uint8Array | null = null
let detachTracking: (() => void) | null = null

function clampByte(value: number): number {
  const rounded = Math.round(value)
  if (!Number.isFinite(rounded)) return 0
  return Math.max(-128, Math.min(127, rounded)) & 0xff
}

function sessionNonce(): Uint8Array | null {
  if (nonce) return nonce
  const source = globalThis.crypto
  if (!source?.getRandomValues) return null
  nonce = source.getRandomValues(new Uint8Array(NONCE_BYTES))
  return nonce
}

function toHex(bytes: Uint8Array): string {
  let out = ''
  for (const byte of bytes) out += byte.toString(16).padStart(2, '0')
  return out
}

function onPointerMove(event: PointerEvent): void {
  const now = performance.now()
  if (last) {
    samples.push(
      clampByte(event.clientX - last.x),
      clampByte(event.clientY - last.y),
      clampByte(now - last.t),
    )
    while (samples.length > MAX_SAMPLES * SAMPLE_BYTES) samples.splice(0, SAMPLE_BYTES)
  }
  last = { x: event.clientX, y: event.clientY, t: now }
}

export function attachGestureTracking(target?: EventTarget): () => void {
  if (detachTracking) return detachTracking
  const host = target ?? globalThis.window
  if (!host?.addEventListener) return () => {}
  const listener = (event: Event) => onPointerMove(event as PointerEvent)
  host.addEventListener('pointermove', listener, { passive: true })
  detachTracking = () => {
    host.removeEventListener('pointermove', listener)
    detachTracking = null
    last = null
  }
  return detachTracking
}

export function resetGestureTracking(): void {
  samples = []
  last = null
}

export function setGestureTrackingActive(active: boolean, target?: EventTarget): void {
  detachTracking?.()
  detachTracking = null
  if (!active) return
  resetGestureTracking()
  attachGestureTracking(target)
}

export function sampleGestureEntropy(): GestureEntropy | null {
  const base = sessionNonce()
  if (!base) return null

  const trail = samples.slice(-MAX_SAMPLES * SAMPLE_BYTES)
  samples = []
  if (trail.length >= MAX_SAMPLES * SAMPLE_BYTES) {
    const bytes = new Uint8Array(NONCE_BYTES + MAX_SAMPLES * SAMPLE_BYTES)
    bytes.set(base, 0)
    trail.forEach((value, index) => {
      bytes[NONCE_BYTES + index] = value
    })
    return { entropy: toHex(bytes), entropySource: 'gesture' }
  }

  const bytes = new Uint8Array(NONCE_BYTES + 8)
  bytes.set(base, 0)
  new DataView(bytes.buffer).setFloat64(NONCE_BYTES, performance.now(), false)
  return { entropy: toHex(bytes), entropySource: 'timing' }
}
