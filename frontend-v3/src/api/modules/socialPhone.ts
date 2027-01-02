import { api } from '../client'
import type { CharacterPortrait } from '../types'

export type PhoneCanonicalEmotion =
  | 'neutral'
  | 'happy'
  | 'shy'
  | 'angry'
  | 'sad'
  | 'surprised'
  | 'serious'
  | 'smug'

export interface PhoneDmMessage {
  id: string
  sender: 'npc' | 'player'
  text: string
  emotion: PhoneCanonicalEmotion | string
  voice_asset_id: string | null
  image_asset_id: string | null
  in_game_time: string
  created_at: string
}

export interface PhoneContact {
  npc_key: string
  name: string
  persona: string
  portrait?: CharacterPortrait | null
  standing_portrait?: CharacterPortrait | null
  affection: number
  last_message: PhoneDmMessage | null
  message_count: number
}

export interface PhoneMomentLike {
  author_type: 'npc' | 'player'
  author_id: string
  author_name: string
}

export interface PhoneMomentComment {
  id: string
  author_type: 'npc' | 'player'
  author_id: string
  author_name: string
  content: string
  reply_to_id: string | null
  created_at: string
}

export interface PhoneMomentPost {
  id: string
  author_type: 'npc' | 'player'
  author_id: string
  author_name: string
  content: string
  location: string
  photo_description: string
  photo_asset_id: string | null
  photo_use_reference: boolean
  likes: PhoneMomentLike[]
  comments: PhoneMomentComment[]
  round_created: number
  created_at: string
}

export interface PhoneScheduleItem {
  id: string
  day_label: string
  start_time: string
  end_time: string
  location: string
  emoji: string
  title: string
  manual_locked: boolean
}

export interface SocialPhoneView {
  ok: boolean
  enabled: boolean
  unread_count: number
  contacts: PhoneContact[]
  threads: Record<string, PhoneDmMessage[]>
  moments: PhoneMomentPost[]
  schedule: Record<string, PhoneScheduleItem[]>
}

export interface PhoneReadResponse {
  ok: boolean
  unread_count: number
}

export interface PhoneSendDmResponse {
  ok: boolean
  player_message: PhoneDmMessage
  replies: PhoneDmMessage[]
  affection_changes: unknown[]
  unread_count: number
}

export interface PhoneCreateMomentPayload {
  content: string
  location?: string
  photo_data?: string
  actor_name?: string
}

export interface PhoneMomentReaction {
  npc_key: string
  liked: boolean
  comment: PhoneMomentComment | null
}

export interface PhoneCreateMomentResponse {
  ok: boolean
  post: PhoneMomentPost
  reactions: PhoneMomentReaction[]
  unread_count: number
}

export interface PhoneGenerateMomentResponse {
  ok: boolean
  post: PhoneMomentPost
  unread_count: number
}

export interface PhoneToggleLikeResponse {
  ok: boolean
  post: PhoneMomentPost
  liked: boolean
}

export interface PhoneAddCommentResponse {
  ok: boolean
  comment: PhoneMomentComment
  reply: PhoneMomentComment | null
  post: PhoneMomentPost
  unread_count: number
}

export interface PhoneGeneratePhotoResponse {
  ok: boolean
  post: PhoneMomentPost
  photo_asset_id: string
  generation_id?: string
}

export interface PhoneGenerateScheduleResponse {
  ok: boolean
  npc_key: string
  items: PhoneScheduleItem[]
}

function phoneBase(gameKey: string): string {
  return `/games/${encodeURIComponent(gameKey)}/phone`
}

export const socialPhoneApi = {
  getView: (gameKey: string) =>
    api<SocialPhoneView>(phoneBase(gameKey)),

  markRead: (gameKey: string) =>
    api<PhoneReadResponse>(`${phoneBase(gameKey)}/read`, {
      method: 'POST',
    }),

  sendDm: (gameKey: string, npcKey: string, text: string, actorUid?: string) =>
    api<PhoneSendDmResponse>(`${phoneBase(gameKey)}/dm/${encodeURIComponent(npcKey)}`, {
      method: 'POST',
      body: JSON.stringify({
        text,
        ...(actorUid ? { actor_uid: actorUid } : {}),
      }),
    }),

  createMoment: (gameKey: string, payload: PhoneCreateMomentPayload) =>
    api<PhoneCreateMomentResponse>(`${phoneBase(gameKey)}/moments`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  generateNpcMoment: (gameKey: string, npcKey?: string) =>
    api<PhoneGenerateMomentResponse>(`${phoneBase(gameKey)}/moments/generate`, {
      method: 'POST',
      body: JSON.stringify(npcKey ? { npc_key: npcKey } : {}),
    }),

  toggleLike: (gameKey: string, postId: string, actorUid?: string) =>
    api<PhoneToggleLikeResponse>(`${phoneBase(gameKey)}/moments/${encodeURIComponent(postId)}/like`, {
      method: 'POST',
      body: JSON.stringify(actorUid ? { actor_uid: actorUid } : {}),
    }),

  addComment: (
    gameKey: string,
    postId: string,
    content: string,
    replyToId?: string | null,
    actorUid?: string,
  ) =>
    api<PhoneAddCommentResponse>(`${phoneBase(gameKey)}/moments/${encodeURIComponent(postId)}/comment`, {
      method: 'POST',
      body: JSON.stringify({
        content,
        ...(replyToId ? { reply_to_id: replyToId } : {}),
        ...(actorUid ? { actor_uid: actorUid } : {}),
      }),
    }),

  generateMomentPhoto: (gameKey: string, postId: string) =>
    api<PhoneGeneratePhotoResponse>(`${phoneBase(gameKey)}/moments/${encodeURIComponent(postId)}/photo`, {
      method: 'POST',
    }),

  generateSchedule: (gameKey: string, npcKey: string) =>
    api<PhoneGenerateScheduleResponse>(`${phoneBase(gameKey)}/schedule/${encodeURIComponent(npcKey)}/generate`, {
      method: 'POST',
    }),
}
