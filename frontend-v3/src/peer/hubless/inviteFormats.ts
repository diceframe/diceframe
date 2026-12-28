import { normalizeStunUrls } from '@/peer/inviteCode'

export const HUBLESS_PREFIX = 'DFD1-'
export const MANUAL_OFFER_PREFIX = 'DFM1-O-'
export const MANUAL_ANSWER_PREFIX = 'DFM1-A-'

const MAX_HUBLESS_CODE_LENGTH = 8192
const MAX_MANUAL_CODE_LENGTH = 48 * 1024
export const MAX_RELAYS = 8
const MAX_MANUAL_CANDIDATES = 48

export interface HublessPeerInvite {
  version: 1
  mode: 'nostr'
  roomId: string
  roomSecret: string
  peerId: string
  hostPeerId: string
  seatProof: string
  gameKey: string
  gameTitle?: string
  actorId?: string
  actorName?: string
  expiresAt: string
  stunUrls: string[]
  relays?: string[]
  experimentalScale?: boolean
}

export interface ManualOfferBundle {
  version: 1
  kind: 'offer'
  roomId: string
  peerId: string
  hostPeerId: string
  seatProof: string
  gameKey: string
  gameTitle?: string
  actorId?: string
  actorName?: string
  expiresAt: string
  stunUrls: string[]
  sdp: string
  candidates: RTCIceCandidateInit[]
}

export interface ManualAnswerBundle {
  version: 1
  kind: 'answer'
  roomId: string
  peerId: string
  seatProof: string
  sdp: string
  candidates: RTCIceCandidateInit[]
}

export interface EncodedHublessInvite {
  peerId: string
  seatProof: string
  inviteCode: string
  actorId?: string
  actorName?: string
  expiresAt: string
}

function encodeBase64Url(value: string): string {
  const bytes = new TextEncoder().encode(value)
  let binary = ''
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  }
  return btoa(binary).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/u, '')
}

function decodeBase64Url(value: string): string {
  const normalized = value.replaceAll('-', '+').replaceAll('_', '/')
  const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '=')
  const binary = atob(padded)
  const bytes = Uint8Array.from(binary, ch => ch.charCodeAt(0))
  return new TextDecoder().decode(bytes)
}

export function randomToken(byteLength = 18): string {
  const bytes = new Uint8Array(byteLength)
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(bytes)
  } else {
    for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256)
  }
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/u, '')
}

export function normalizeRelayUrls(value: string | readonly string[] | undefined): string[] {
  if (!value) return []
  const items = (typeof value === 'string' ? [value] : value)
    .flatMap(entry => entry.split(/[\s,;]+/u))
    .filter(Boolean)
  if (items.length > MAX_RELAYS) throw new Error('too_many_relay_urls')
  const out: string[] = []
  for (const item of items) {
    let parsed: URL
    try {
      parsed = new URL(item)
    } catch {
      throw new Error('invalid_relay_url')
    }
    if ((parsed.protocol !== 'wss:' && parsed.protocol !== 'ws:') || parsed.username || parsed.password) {
      throw new Error('invalid_relay_url')
    }
    const clean = parsed.toString()
    if (!out.includes(clean)) out.push(clean)
  }
  return out
}

export function encodeHublessInvite(invite: HublessPeerInvite): string {
  const normalizedStun = normalizeStunUrls(invite.stunUrls)
  const normalizedRelays = normalizeRelayUrls(invite.relays)
  const payload: HublessPeerInvite = {
    version: 1,
    mode: 'nostr',
    roomId: invite.roomId.trim(),
    roomSecret: invite.roomSecret.trim(),
    peerId: invite.peerId.trim(),
    hostPeerId: invite.hostPeerId.trim(),
    seatProof: invite.seatProof.trim(),
    gameKey: invite.gameKey.trim(),
    ...(invite.gameTitle?.trim() ? { gameTitle: invite.gameTitle.trim().slice(0, 120) } : {}),
    ...(invite.actorId?.trim() ? { actorId: invite.actorId.trim().slice(0, 128) } : {}),
    ...(invite.actorName?.trim() ? { actorName: invite.actorName.trim().slice(0, 200) } : {}),
    expiresAt: invite.expiresAt,
    stunUrls: normalizedStun,
    ...(normalizedRelays.length ? { relays: normalizedRelays } : {}),
    ...(invite.experimentalScale ? { experimentalScale: true } : {}),
  }
  return `${HUBLESS_PREFIX}${encodeBase64Url(JSON.stringify(payload))}`
}

export function decodeHublessInvite(raw: string): HublessPeerInvite {
  const compact = String(raw || '').trim()
  if (!compact.startsWith(HUBLESS_PREFIX) || compact.length > MAX_HUBLESS_CODE_LENGTH) {
    throw new Error('invalid_invite')
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(decodeBase64Url(compact.slice(HUBLESS_PREFIX.length)))
  } catch {
    throw new Error('invalid_invite')
  }
  if (!parsed || typeof parsed !== 'object') throw new Error('invalid_invite')
  const inv = parsed as Partial<HublessPeerInvite>
  if (
    inv.version !== 1
    || inv.mode !== 'nostr'
    || !isSafeToken(inv.roomId, 12, 64)
    || !isSafeToken(inv.roomSecret, 16, 128)
    || !isPeerId(inv.peerId, 'p')
    || !isPeerId(inv.hostPeerId, 'h')
    || !isSafeToken(inv.seatProof, 16, 128)
    || typeof inv.gameKey !== 'string'
    || !inv.gameKey.trim()
    || inv.gameKey.length > 512
    || typeof inv.expiresAt !== 'string'
    || !Number.isFinite(Date.parse(inv.expiresAt))
    || !Array.isArray(inv.stunUrls)
  ) {
    throw new Error('invalid_invite')
  }
  const stunUrls = normalizeStunUrls(inv.stunUrls)
  const relays = inv.relays ? normalizeRelayUrls(inv.relays) : undefined
  return {
    version: 1,
    mode: 'nostr',
    roomId: inv.roomId,
    roomSecret: inv.roomSecret,
    peerId: inv.peerId,
    hostPeerId: inv.hostPeerId,
    seatProof: inv.seatProof,
    gameKey: inv.gameKey.trim(),
    ...(typeof inv.gameTitle === 'string' && inv.gameTitle.trim() ? { gameTitle: inv.gameTitle.trim().slice(0, 120) } : {}),
    ...(typeof inv.actorId === 'string' && inv.actorId.trim() ? { actorId: inv.actorId.trim().slice(0, 128) } : {}),
    ...(typeof inv.actorName === 'string' && inv.actorName.trim() ? { actorName: inv.actorName.trim().slice(0, 200) } : {}),
    expiresAt: inv.expiresAt,
    stunUrls,
    ...(relays?.length ? { relays } : {}),
    ...(inv.experimentalScale === true ? { experimentalScale: true } : {}),
  }
}

export function encodeManualOffer(bundle: ManualOfferBundle): string {
  const payload: ManualOfferBundle = {
    ...bundle,
    version: 1,
    kind: 'offer',
    stunUrls: normalizeStunUrls(bundle.stunUrls),
    candidates: bundle.candidates.slice(0, MAX_MANUAL_CANDIDATES),
  }
  return `${MANUAL_OFFER_PREFIX}${encodeBase64Url(JSON.stringify(payload))}`
}

export function decodeManualOffer(raw: string): ManualOfferBundle {
  const compact = String(raw || '').trim()
  if (!compact.startsWith(MANUAL_OFFER_PREFIX) || compact.length > MAX_MANUAL_CODE_LENGTH) {
    throw new Error('invalid_invite')
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(decodeBase64Url(compact.slice(MANUAL_OFFER_PREFIX.length)))
  } catch {
    throw new Error('invalid_invite')
  }
  if (!parsed || typeof parsed !== 'object') throw new Error('invalid_invite')
  const offer = parsed as Partial<ManualOfferBundle>
  if (
    offer.version !== 1
    || offer.kind !== 'offer'
    || !isSafeToken(offer.roomId, 8, 64)
    || !isPeerId(offer.peerId, 'p')
    || !isPeerId(offer.hostPeerId, 'h')
    || !isSafeToken(offer.seatProof, 16, 128)
    || typeof offer.gameKey !== 'string'
    || !offer.gameKey.trim()
    || typeof offer.sdp !== 'string'
    || !offer.sdp.includes('v=0')
    || !Array.isArray(offer.candidates)
    || typeof offer.expiresAt !== 'string'
    || !Number.isFinite(Date.parse(offer.expiresAt))
  ) {
    throw new Error('invalid_invite')
  }
  return {
    ...(offer as ManualOfferBundle),
    stunUrls: normalizeStunUrls(Array.isArray(offer.stunUrls) ? offer.stunUrls : []),
    candidates: offer.candidates.slice(0, MAX_MANUAL_CANDIDATES),
  }
}

export function encodeManualAnswer(bundle: ManualAnswerBundle): string {
  const payload: ManualAnswerBundle = {
    ...bundle,
    version: 1,
    kind: 'answer',
    candidates: bundle.candidates.slice(0, MAX_MANUAL_CANDIDATES),
  }
  return `${MANUAL_ANSWER_PREFIX}${encodeBase64Url(JSON.stringify(payload))}`
}

export function decodeManualAnswer(raw: string): ManualAnswerBundle {
  const compact = String(raw || '').trim()
  if (!compact.startsWith(MANUAL_ANSWER_PREFIX) || compact.length > MAX_MANUAL_CODE_LENGTH) {
    throw new Error('invalid_invite')
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(decodeBase64Url(compact.slice(MANUAL_ANSWER_PREFIX.length)))
  } catch {
    throw new Error('invalid_invite')
  }
  if (!parsed || typeof parsed !== 'object') throw new Error('invalid_invite')
  const answer = parsed as Partial<ManualAnswerBundle>
  if (
    answer.version !== 1
    || answer.kind !== 'answer'
    || !isSafeToken(answer.roomId, 8, 64)
    || !isPeerId(answer.peerId, 'p')
    || !isSafeToken(answer.seatProof, 16, 128)
    || typeof answer.sdp !== 'string'
    || !answer.sdp.includes('v=0')
    || !Array.isArray(answer.candidates)
  ) {
    throw new Error('invalid_invite')
  }
  return {
    ...(answer as ManualAnswerBundle),
    candidates: answer.candidates.slice(0, MAX_MANUAL_CANDIDATES),
  }
}

function isSafeToken(value: unknown, min: number, max: number): value is string {
  return typeof value === 'string' && value.length >= min && value.length <= max && /^[A-Za-z0-9_-]+$/u.test(value)
}

function isPeerId(value: unknown, prefix: 'h' | 'p'): value is string {
  return typeof value === 'string' && new RegExp(`^${prefix}_[A-Za-z0-9_-]{8,64}$`, 'u').test(value)
}
