export interface KpQuestionResponse {
  ok?: boolean
  answer?: string
  reply?: string
  text?: string
  visibility?: 'private' | 'party'
  action_consumed?: boolean
  advanced?: boolean
  round_number?: number
}

export type KpNegotiationStance = 'open' | 'ruling_stands' | 'rule_path' | 'clarified'

export interface KpNegotiateResponse {
  ok?: boolean
  reply?: string
  stance?: KpNegotiationStance
  ruling_memo?: string
  condition?: string
  turn_number?: number
  max_turns?: number
  turns_remaining?: number
  appeals_used?: number
  max_appeals?: number
  is_multiplayer?: boolean
  visibility?: 'private' | 'party'
  round_number?: number
}

export interface KpAdoptRulingResponse {
  ok?: boolean
  target_round?: number
  ruling_memo?: string
  condition?: string
  visibility?: 'party'
}
