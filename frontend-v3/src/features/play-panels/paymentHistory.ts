import type { GameDetail, PlayerSeat } from '@/api/types'
import { resolveCurrencyLabel } from '@/pages/play/characterDossier'

export interface PaymentHistoryRecord {
  id: string
  proposal_id: string
  kind: 'payment' | 'purchase' | 'refund' | string
  status: 'committed' | 'reversed' | string
  settlement_stage: string
  amount: number
  payer_uid: string
  recipient_uid: string
  reason: string
  items: string[]
  round: number
  committed_at: string
  reversed_at: string
}

export type TranslateFn = (key: string, params?: Record<string, unknown>) => string

function readString(value: unknown): string {
  return typeof value === 'string' ? value : value == null ? '' : String(value)
}

function normalizeRecord(raw: unknown): PaymentHistoryRecord | null {
  if (!raw || typeof raw !== 'object') return null
  const row = raw as Record<string, unknown>
  const amount = Number(row.amount ?? 0)
  const round = Number(row.round ?? 0)
  const items = Array.isArray(row.items)
    ? row.items.map(readString).filter(Boolean)
    : []
  return {
    id: readString(row.id),
    proposal_id: readString(row.proposal_id),
    kind: readString(row.kind) || 'payment',
    status: readString(row.status) || 'committed',
    settlement_stage: readString(row.settlement_stage) || 'final',
    amount: Number.isFinite(amount) ? Math.max(0, Math.round(amount)) : 0,
    payer_uid: readString(row.payer_uid),
    recipient_uid: readString(row.recipient_uid),
    reason: readString(row.reason),
    items,
    round: Number.isFinite(round) ? round : 0,
    committed_at: readString(row.committed_at),
    reversed_at: readString(row.reversed_at),
  }
}

export function readPaymentHistory(game: GameDetail | null | undefined): PaymentHistoryRecord[] {
  const raw = (game as Record<string, unknown> | null | undefined)?.economy_transactions
  if (!Array.isArray(raw)) return []
  const rows: PaymentHistoryRecord[] = []
  for (const item of raw) {
    const normalized = normalizeRecord(item)
    if (normalized) rows.push(normalized)
  }
  return rows
}

export function paymentKindKey(kind: string): string {
  if (kind === 'purchase') return 'paymentHistoryKindPurchase'
  if (kind === 'refund') return 'paymentHistoryKindRefund'
  return 'paymentHistoryKindPayment'
}

export function paymentAmountPrefix(kind: string): string {
  if (kind === 'refund') return '+'
  return '-'
}

export function playerDisplayName(
  uid: string | undefined,
  players: PlayerSeat[],
  t: TranslateFn,
): string {
  const id = String(uid || '')
  if (!id) return t('paymentHistoryWorld')
  const seat = players.find(player => player.user_id === id)
  return seat?.character_name || id
}

export function currencyLabelForRecord(
  record: PaymentHistoryRecord,
  game: GameDetail | null,
  players: PlayerSeat[],
  t: TranslateFn,
): string {
  const payer = players.find(player => player.user_id === record.payer_uid)
  const currency = payer?.character_sheet?.currency as Record<string, unknown> | undefined
  const fallbackGame = (game || {}) as GameDetail
  return resolveCurrencyLabel(currency, fallbackGame, t)
}

export function formatPaymentTime(iso: string, locale: string): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString(locale, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}
