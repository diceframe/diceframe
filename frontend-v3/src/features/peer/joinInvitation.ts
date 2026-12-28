import { decodePeerInvite } from '@/peer/inviteCode'
import {
  HUBLESS_PREFIX,
  MANUAL_ANSWER_PREFIX,
  MANUAL_OFFER_PREFIX,
  decodeHublessInvite,
  decodeManualAnswer,
  decodeManualOffer,
  type HublessPeerInvite,
  type ManualAnswerBundle,
  type ManualOfferBundle,
} from '@/peer/hubless/inviteFormats'

export type InvalidJoinInvitationReason =
  | 'link'
  | 'code'
  | 'input'
  | 'missing-game'
  | 'unsupported-link'
  | 'expired-code'

export type JoinInvitation =
  | { kind: 'empty' }
  | { kind: 'link'; url: string; origin: string; gameKey: string; hasSeatToken: boolean }
  | { kind: 'hubless'; code: string; invite: HublessPeerInvite }
  | { kind: 'manual-offer'; code: string; offer: ManualOfferBundle }
  | { kind: 'manual-answer'; code: string; answer: ManualAnswerBundle }
  | { kind: 'peer'; code: string }
  | { kind: 'invalid'; reason: InvalidJoinInvitationReason }

export const joinInvitationErrorKeys: Record<InvalidJoinInvitationReason, string> = {
  link: 'friendJoinInvalidLink',
  code: 'friendJoinInvalidCode',
  input: 'friendJoinInvalidInput',
  'missing-game': 'friendJoinMissingGame',
  'unsupported-link': 'friendJoinUnsupportedLink',
  'expired-code': 'peerInviteExpired',
}

/** Unwrap `diceframe://join?url=...` or `diceframe://join?invite=...` deep links. */
export function unwrapDeepLinkInvitation(raw: string): string {
  const input = String(raw || '').trim()
  if (!/^diceframe:\/\//iu.test(input)) return input
  try {
    const parsed = new URL(input)
    const embedded = parsed.searchParams.get('url') || parsed.searchParams.get('invite') || ''
    return embedded.trim() || input
  } catch {
    return input
  }
}

/** Classify locally; never probe the pasted host or consume a one-time code. */
export function classifyJoinInvitation(value: string): JoinInvitation {
  const input = unwrapDeepLinkInvitation(value)
  if (!input) return { kind: 'empty' }

  if (input.startsWith(HUBLESS_PREFIX)) {
    try {
      const invite = decodeHublessInvite(input)
      if (Date.parse(invite.expiresAt) <= Date.now()) return { kind: 'invalid', reason: 'expired-code' }
      return { kind: 'hubless', code: input, invite }
    } catch {
      return { kind: 'invalid', reason: 'code' }
    }
  }

  if (input.startsWith(MANUAL_OFFER_PREFIX)) {
    try {
      const offer = decodeManualOffer(input)
      if (Date.parse(offer.expiresAt) <= Date.now()) return { kind: 'invalid', reason: 'expired-code' }
      return { kind: 'manual-offer', code: input, offer }
    } catch {
      return { kind: 'invalid', reason: 'code' }
    }
  }

  if (input.startsWith(MANUAL_ANSWER_PREFIX)) {
    try {
      const answer = decodeManualAnswer(input)
      return { kind: 'manual-answer', code: input, answer }
    } catch {
      return { kind: 'invalid', reason: 'code' }
    }
  }

  if (input.startsWith('DFP2-')) {
    try {
      const invite = decodePeerInvite(input)
      if (Date.parse(invite.expiresAt) <= Date.now()) return { kind: 'invalid', reason: 'expired-code' }
      return { kind: 'peer', code: input }
    } catch {
      return { kind: 'invalid', reason: 'code' }
    }
  }

  if (!/^https?:\/\//iu.test(input)) return { kind: 'invalid', reason: 'input' }
  if (input.length > 8192 || [...input].some(character => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127)) {
    return { kind: 'invalid', reason: 'link' }
  }

  let url: URL
  try {
    url = new URL(input)
  } catch {
    return { kind: 'invalid', reason: 'link' }
  }
  if (url.username || url.password) return { kind: 'invalid', reason: 'link' }

  const [path, query = ''] = url.hash.slice(1).split('?', 2)
  const params = new URLSearchParams(query)
  if (
    (path !== '/join' && path !== '/play')
    || params.get('peer') === '1'
    || (path === '/play' && params.get('share') !== '1')
  ) {
    return { kind: 'invalid', reason: 'unsupported-link' }
  }
  const gameKey = params.get('game')?.trim() || ''
  if (!gameKey) return { kind: 'invalid', reason: 'missing-game' }
  if (params.getAll('game').length !== 1 || gameKey.length > 512) {
    return { kind: 'invalid', reason: 'link' }
  }

  return {
    kind: 'link',
    url: input,
    origin: url.origin,
    gameKey,
    hasSeatToken: Boolean(params.get('seat')?.trim() || params.get('token')?.trim()),
  }
}

export function buildDesktopDeepLink(webUrl: string): string {
  return `diceframe://join?url=${encodeURIComponent(webUrl)}`
}
