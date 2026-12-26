import {
  ALL_PEER_CAPABILITIES,
  PLAYER_OPERATION_SPECS,
  type PeerCapabilityGroup,
  type PeerGameOperation,
} from '@/peer/game/operationRegistry'

export type { PeerCapabilityGroup, PeerGameOperation }

const APPLICATION_VERSION = 1
export const CURRENT_PROTOCOL_VERSION = 2
export const MAX_APPLICATION_BYTES = 2 * 1024 * 1024

const GAME_OPERATIONS = new Set<PeerGameOperation>(
  PLAYER_OPERATION_SPECS.map(spec => spec.operation),
)

const KNOWN_CAPABILITIES = new Set<string>(ALL_PEER_CAPABILITIES)

export interface PeerGameEventPayload {
  event: 'state.changed' | 'sse.event' | 'sse.revoked'
  event_type?: string
  cursor?: string
  payload?: Record<string, unknown>
  error_code?: string
  needs_room_password?: boolean
}

export type PeerApplicationMessage =
  | { version: 1; type: 'session.ping'; id: string; sent_at: number }
  | { version: 1; type: 'session.pong'; id: string; sent_at: number }
  | {
    version: 1
    type: 'session.hello'
    id: string
    protocol_version: number
    capabilities: string[]
    app_version?: string
  }
  | {
    version: 1
    type: 'session.welcome'
    id: string
    protocol_version: number
    capabilities: string[]
    game_key: string
    app_version?: string
  }
  | {
    version: 1
    type: 'game.request'
    id: string
    operation: PeerGameOperation
    payload: Record<string, unknown>
  }
  | {
    version: 1
    type: 'game.response'
    id: string
    request_id: string
    ok: boolean
    payload?: Record<string, unknown>
    error?: string
  }
  | ({ version: 1; type: 'game.event'; id: string } & PeerGameEventPayload)

let fallbackSequence = 0

function messageId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  fallbackSequence += 1
  return `local-${Date.now()}-${fallbackSequence}`
}

export function encodeApplicationMessage(message: PeerApplicationMessage): string {
  return JSON.stringify(message)
}

export function encodeHeartbeat(type: 'session.ping' | 'session.pong', sentAt: number): string {
  return encodeApplicationMessage(createHeartbeat(type, sentAt))
}

export function createHeartbeat(
  type: 'session.ping' | 'session.pong',
  sentAt: number,
): Extract<PeerApplicationMessage, { type: 'session.ping' | 'session.pong' }> {
  return {
    version: APPLICATION_VERSION,
    type,
    id: messageId(),
    sent_at: sentAt,
  }
}

export function createSessionHello(
  capabilities: readonly string[] = ALL_PEER_CAPABILITIES,
  appVersion?: string,
): Extract<PeerApplicationMessage, { type: 'session.hello' }> {
  return {
    version: APPLICATION_VERSION,
    type: 'session.hello',
    id: messageId(),
    protocol_version: CURRENT_PROTOCOL_VERSION,
    capabilities: [...capabilities],
    ...(appVersion ? { app_version: appVersion.slice(0, 64) } : {}),
  }
}

export function createSessionWelcome(
  gameKey: string,
  capabilities: readonly string[] = ALL_PEER_CAPABILITIES,
  appVersion?: string,
): Extract<PeerApplicationMessage, { type: 'session.welcome' }> {
  return {
    version: APPLICATION_VERSION,
    type: 'session.welcome',
    id: messageId(),
    protocol_version: CURRENT_PROTOCOL_VERSION,
    capabilities: [...capabilities],
    game_key: gameKey.slice(0, 512),
    ...(appVersion ? { app_version: appVersion.slice(0, 64) } : {}),
  }
}

export function createGameRequest(
  operation: PeerGameOperation,
  payload: Record<string, unknown>,
): Extract<PeerApplicationMessage, { type: 'game.request' }> {
  return {
    version: APPLICATION_VERSION,
    type: 'game.request',
    id: messageId(),
    operation,
    payload,
  }
}

export function createGameResponse(
  requestId: string,
  ok: boolean,
  payload?: Record<string, unknown>,
  error?: string,
): Extract<PeerApplicationMessage, { type: 'game.response' }> {
  return {
    version: APPLICATION_VERSION,
    type: 'game.response',
    id: messageId(),
    request_id: requestId,
    ok,
    ...(payload ? { payload } : {}),
    ...(error ? { error: error.slice(0, 500) } : {}),
  }
}

export function createGameChangedEvent(
  detail?: Omit<PeerGameEventPayload, 'event'> & { event?: PeerGameEventPayload['event'] },
): Extract<PeerApplicationMessage, { type: 'game.event' }> {
  return {
    version: APPLICATION_VERSION,
    type: 'game.event',
    id: messageId(),
    event: detail?.event ?? 'state.changed',
    ...(detail?.event_type ? { event_type: detail.event_type.slice(0, 80) } : {}),
    ...(detail?.cursor ? { cursor: detail.cursor.slice(0, 128) } : {}),
    ...(detail?.payload ? { payload: detail.payload } : {}),
    ...(detail?.error_code ? { error_code: detail.error_code.slice(0, 80) } : {}),
    ...(detail?.needs_room_password !== undefined
      ? { needs_room_password: Boolean(detail.needs_room_password) }
      : {}),
  }
}

export function intersectCapabilities(
  local: readonly string[],
  remote: readonly string[],
): PeerCapabilityGroup[] {
  const remoteSet = new Set(remote)
  return local.filter(
    (item): item is PeerCapabilityGroup => KNOWN_CAPABILITIES.has(item) && remoteSet.has(item),
  )
}

export function parseApplicationMessage(raw: string): PeerApplicationMessage {
  if (new TextEncoder().encode(raw).byteLength > MAX_APPLICATION_BYTES) {
    throw new Error('application_message_too_large')
  }
  let value: unknown
  try {
    value = JSON.parse(raw)
  } catch {
    throw new Error('invalid_application_message')
  }
  if (!value || typeof value !== 'object') throw new Error('invalid_application_message')
  const message = value as Record<string, unknown>
  if (message.version !== APPLICATION_VERSION || !isMessageId(message.id)) {
    throw new Error('invalid_application_message')
  }
  if (message.type === 'session.ping' || message.type === 'session.pong') {
    if (typeof message.sent_at !== 'number' || !Number.isFinite(message.sent_at)) {
      throw new Error('invalid_application_message')
    }
    return message as PeerApplicationMessage
  }
  if (message.type === 'session.hello') {
    if (
      typeof message.protocol_version !== 'number'
      || !Number.isInteger(message.protocol_version)
      || message.protocol_version < 1
      || !Array.isArray(message.capabilities)
      || message.capabilities.some(item => typeof item !== 'string' || item.length > 64)
    ) {
      throw new Error('invalid_application_message')
    }
    return message as PeerApplicationMessage
  }
  if (message.type === 'session.welcome') {
    if (
      typeof message.protocol_version !== 'number'
      || !Number.isInteger(message.protocol_version)
      || message.protocol_version < 1
      || typeof message.game_key !== 'string'
      || !message.game_key
      || !Array.isArray(message.capabilities)
      || message.capabilities.some(item => typeof item !== 'string' || item.length > 64)
    ) {
      throw new Error('invalid_application_message')
    }
    return message as PeerApplicationMessage
  }
  if (message.type === 'game.request') {
    if (
      typeof message.operation !== 'string'
      || !GAME_OPERATIONS.has(message.operation as PeerGameOperation)
      || !isPlainObject(message.payload)
    ) {
      throw new Error('invalid_application_message')
    }
    return message as PeerApplicationMessage
  }
  if (message.type === 'game.response') {
    if (
      typeof message.request_id !== 'string'
      || !isMessageId(message.request_id)
      || typeof message.ok !== 'boolean'
      || (message.payload !== undefined && !isPlainObject(message.payload))
      || (
        message.error !== undefined
        && (typeof message.error !== 'string' || message.error.length > 500)
      )
    ) {
      throw new Error('invalid_application_message')
    }
    return message as PeerApplicationMessage
  }
  if (
    message.type === 'game.event'
    && (
      message.event === 'state.changed'
      || message.event === 'sse.event'
      || message.event === 'sse.revoked'
    )
  ) {
    if (message.payload !== undefined && !isPlainObject(message.payload)) {
      throw new Error('invalid_application_message')
    }
    return message as PeerApplicationMessage
  }
  throw new Error('unsupported_application_message')
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

function isMessageId(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0 && value.length <= 100
}
