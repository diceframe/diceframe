/** Communication-link projection (OPEN-S3) carried by the gameplay payload. */

export interface RulesetCommReply {
  from: string
  from_name: string
  text: string
  at_minute: number
}

export interface RulesetCommSendingMessage {
  id: string
  channel: 'sending'
  spell_ref: string
  sender: string
  sender_name: string
  target_label: string
  target_actor: string
  target_name: string
  status: 'delivered' | 'awaiting_gm' | 'blocked' | 'failed_cross_plane' | string
  text: string
  at_minute: number
  answered: boolean
  reply?: RulesetCommReply | null
  can_reply?: boolean
  can_block?: boolean
  can_judge?: boolean
}

export interface RulesetCommBondMessage {
  id: string
  channel: 'bond'
  link_id: string
  spell_ref: string
  sender: string
  sender_name: string
  text: string
  at_minute: number
}

export type RulesetCommMessage = RulesetCommSendingMessage | RulesetCommBondMessage

export interface RulesetCommLink {
  id: string
  spell_ref: string
  caster: string
  members: string[]
  member_names: Record<string, string>
  others: string[]
  created_minute: number
  expires_at_minute: number
  active: boolean
  ended_reason: string
  can_send: boolean
}

export interface RulesetCommPartyMember {
  actor_id: string
  name: string
  self: boolean
}

export interface RulesetCommunications {
  messages: RulesetCommMessage[]
  links: RulesetCommLink[]
  party: RulesetCommPartyMember[]
  is_gm: boolean
  planes?: string[]
}
