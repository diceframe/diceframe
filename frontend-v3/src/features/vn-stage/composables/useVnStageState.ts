import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { apiBlob } from '@/api/client'
import { gamePortraitAssetPath } from '@/api/sceneImages'
import type { CharacterPortrait, LogEntry, PlayerSeat, StorySequence } from '@/api/types'
import {
  assignStageSlots,
  normalizeEmotion,
  type CanonicalEmotion,
  type Live2DControlPolicy,
  type StageActorSpec,
  type VnBeatItem,
} from '../engine/types'

export interface UseVnStageStateOptions {
  gameKey: Ref<string>
  ruleId?: Ref<string | undefined>
  npcs: Ref<Array<Record<string, unknown>>>
  players?: Ref<PlayerSeat[]>
  logEntries?: Ref<LogEntry[]>
  beats: Ref<VnBeatItem[]>
  currentIndex: Ref<number>
  maxVisibleActors?: number
}

interface NpcAssetRecord {
  actorId: string
  aliases: string[]
  displayName: string
  standingPortrait?: CharacterPortrait | null
  expressions?: Record<string, CharacterPortrait | string>
  portrait?: CharacterPortrait | null
  live2dUrl?: string
  live2dControls?: Live2DControlPolicy
}

function asPortraitRef(value: unknown): CharacterPortrait | null {
  if (!value || typeof value !== 'object') return null
  const obj = value as Record<string, unknown>
  if (typeof obj.url === 'string' && obj.url.trim()) {
    return { url: obj.url.trim() }
  }
  if (typeof obj.kind === 'string') {
    return obj as unknown as CharacterPortrait
  }
  return null
}

function isDirectUrl(value: string): boolean {
  return /^(https?:|data:|blob:|\/)/i.test(value)
}

function isExplicitCustomAvatar(avatarRef: CharacterPortrait | null | undefined): boolean {
  if (!avatarRef) return false
  if (avatarRef.kind === 'upload' || avatarRef.kind === 'generated') return true
  return typeof avatarRef.url === 'string' && avatarRef.url.trim().length > 0
}

function standingPortraitPath(gameKey: string, refObj: CharacterPortrait | null | undefined): string {
  if (!refObj) return ''
  if (typeof refObj.url === 'string' && refObj.url.trim()) return refObj.url.trim()
  if (refObj.kind === 'upload' && refObj.asset_id) {
    return `/standing-portraits/${encodeURIComponent(refObj.asset_id)}`
  }
  return gamePortraitAssetPath(gameKey, refObj)
}

function parseExpressionsMap(rawExpressions: unknown): Record<string, CharacterPortrait | string> | undefined {
  if (!rawExpressions || typeof rawExpressions !== 'object') return undefined
  const expressions: Record<string, CharacterPortrait | string> = {}
  for (const [k, v] of Object.entries(rawExpressions as Record<string, unknown>)) {
    if (typeof v === 'string' && v.trim()) {
      expressions[k] = v.trim()
    } else {
      const parsed = asPortraitRef(v)
      if (parsed) expressions[k] = parsed
    }
  }
  return Object.keys(expressions).length ? expressions : undefined
}

function parseNpcRecord(raw: Record<string, unknown>): NpcAssetRecord | null {
  const aliasSet = new Set<string>()
  for (const candidate of [raw.npc_id, raw.npc_key, raw.id, raw.speaker_id, raw.name, raw.display_name]) {
    const clean = String(candidate || '').trim()
    if (clean) aliasSet.add(clean)
  }
  const actorId = String(raw.npc_id || raw.npc_key || raw.id || raw.speaker_id || raw.name || '').trim()
  if (!actorId) return null
  const displayName = String(raw.name || raw.display_name || actorId).trim()
  const standingPortrait = asPortraitRef(raw.standing_portrait)
  const portrait = asPortraitRef(raw.portrait)
  const expressions = parseExpressionsMap(raw.standing_portrait_expressions)
  const live2dModel = raw.live2d_model
  const live2dUrl =
    typeof live2dModel === 'string'
      ? live2dModel.trim()
      : (live2dModel && typeof live2dModel === 'object' && typeof (live2dModel as Record<string, unknown>).url === 'string'
          ? String((live2dModel as Record<string, unknown>).url).trim()
          : '')
  const rawControls = raw.live2d_controls
  const live2dControls =
    rawControls && typeof rawControls === 'object'
      ? (rawControls as Live2DControlPolicy)
      : undefined

  return {
    actorId,
    aliases: [...aliasSet],
    displayName,
    standingPortrait,
    expressions,
    portrait,
    live2dUrl: live2dUrl || undefined,
    live2dControls,
  }
}

function parsePlayerRecord(player: PlayerSeat): NpcAssetRecord | null {
  const sheet = (player.character_sheet || {}) as Record<string, unknown>
  const actorId = String(player.user_id || '').trim()
  const displayName = String(player.character_name || player.name || actorId).trim()
  if (!actorId && !displayName) return null
  const aliases = [...new Set([actorId, displayName, String(player.name || '').trim()].filter(Boolean))]
  return {
    actorId: actorId || displayName,
    aliases,
    displayName,
    standingPortrait: asPortraitRef(sheet.standing_portrait),
    expressions: parseExpressionsMap(sheet.standing_portrait_expressions),
    portrait: asPortraitRef(sheet.portrait || player.portrait),
  }
}

function pickEntryStory(entry: LogEntry | undefined): StorySequence | null {
  if (!entry) return null
  const idx = typeof entry.current_swipe === 'number' ? entry.current_swipe : -1
  if (idx >= 0 && Array.isArray(entry.swipes) && entry.swipes[idx] && typeof entry.swipes[idx] === 'object') {
    const sw = entry.swipes[idx] as { story?: StorySequence }
    if (sw.story && Array.isArray(sw.story.segments) && sw.story.segments.length) return sw.story
  }
  if (entry.story && Array.isArray(entry.story.segments) && entry.story.segments.length) return entry.story
  return null
}

/**
 * Resolves `npcs` and active/recent `story.segments` speakers into normalized
 * `StageActorSpec[]` entries ready for `PixiStageController.syncActors()`.
 * Handles auth-protected asset blob resolution and releases all blob URLs on unmount.
 */
export function useVnStageState(options: UseVnStageStateOptions) {
  const maxVisibleActors = Math.min(Math.max(options.maxVisibleActors ?? 4, 1), 7)
  const resolvedUrls = ref<Record<string, string>>({})
  const blobCache = new Map<string, string>()
  const inflight = new Map<string, Promise<void>>()
  let disposed = false

  function revokeAllBlobs() {
    for (const url of blobCache.values()) {
      if (url.startsWith('blob:')) URL.revokeObjectURL(url)
    }
    blobCache.clear()
    inflight.clear()
  }

  function ensurePathResolved(apiPath: string): string {
    if (!apiPath) return ''
    if (isDirectUrl(apiPath) && !apiPath.startsWith('/games/') && !apiPath.startsWith('/standing-portraits/') && !apiPath.startsWith('/avatars/') && !apiPath.startsWith('/generated-images/')) {
      return apiPath
    }
    const existing = blobCache.get(apiPath)
    if (existing) return existing
    if (!inflight.has(apiPath) && !disposed) {
      const req = apiBlob(apiPath)
        .then(async (res) => {
          const objectUrl = URL.createObjectURL(await res.blob())
          if (disposed) {
            URL.revokeObjectURL(objectUrl)
            return
          }
          blobCache.set(apiPath, objectUrl)
          resolvedUrls.value = { ...resolvedUrls.value, [apiPath]: objectUrl }
        })
        .catch(() => {
          // Leave unresolved so renderer gracefully falls back to base portrait or avatar card.
        })
        .finally(() => {
          inflight.delete(apiPath)
        })
      inflight.set(apiPath, req)
    }
    return resolvedUrls.value[apiPath] || ''
  }

  const npcIndex = computed(() => {
    const byKey = new Map<string, NpcAssetRecord>()
    const byName = new Map<string, NpcAssetRecord>()
    const npcList: NpcAssetRecord[] = []
    const register = (parsed: NpcAssetRecord, includeInMentions: boolean) => {
      for (const alias of parsed.aliases) {
        byKey.set(alias, parsed)
        byKey.set(alias.toLowerCase(), parsed)
      }
      byName.set(parsed.displayName, parsed)
      byName.set(parsed.displayName.toLowerCase(), parsed)
      if (includeInMentions) npcList.push(parsed)
    }
    for (const raw of options.npcs.value || []) {
      const parsed = parseNpcRecord(raw)
      if (parsed) register(parsed, true)
    }
    for (const player of options.players?.value || []) {
      const parsed = parsePlayerRecord(player)
      if (parsed && !byKey.has(parsed.actorId)) register(parsed, false)
    }
    // Longest display names first so mentions match specific names cleanly.
    npcList.sort((a, b) => b.displayName.length - a.displayName.length)
    return { byKey, byName, npcList }
  })

  function lookupActorRecord(actorId: string, displayName: string): NpcAssetRecord | undefined {
    const idTrim = actorId.trim()
    const nameTrim = displayName.trim()
    return (
      npcIndex.value.byKey.get(idTrim)
      || npcIndex.value.byKey.get(idTrim.toLowerCase())
      || npcIndex.value.byName.get(nameTrim)
      || npcIndex.value.byName.get(nameTrim.toLowerCase())
    )
  }

  const visibleSpeakers = computed(() => {
    const list = options.beats.value
    const idx = Math.min(Math.max(options.currentIndex.value, 0), Math.max(list.length - 1, 0))
    const current = list[idx] ?? null
    const seen = new Map<string, { actorId: string; displayName: string; emotion: CanonicalEmotion; portrait?: CharacterPortrait | null; isSpeaking: boolean }>()

    const addSpeaker = (
      rawId: string | undefined,
      rawName: string | undefined,
      emotion: CanonicalEmotion,
      portrait: CharacterPortrait | null | undefined,
      isSpeaking: boolean,
    ) => {
      if (seen.size >= maxVisibleActors) return
      const matched = lookupActorRecord(rawId || '', rawName || '')
      const canonicalKey = matched?.actorId || String(rawId || rawName || '').trim()
      if (!canonicalKey || seen.has(canonicalKey)) return
      seen.set(canonicalKey, {
        actorId: canonicalKey,
        displayName: matched?.displayName || String(rawName || rawId || canonicalKey).trim(),
        emotion,
        portrait: portrait ?? null,
        isSpeaking,
      })
    }

    const currentSpeakerMatched = current?.kind === 'dialogue'
      ? lookupActorRecord(current.speakerId || '', current.speakerName || '')
      : undefined
    const currentSpeakerKey = current?.kind === 'dialogue'
      ? (currentSpeakerMatched?.actorId || String(current.speakerId || current.speakerName || '').trim())
      : ''

    // 1. Walk backward from current beat to keep recent co-scene speakers on stage.
    for (let i = idx; i >= 0 && seen.size < maxVisibleActors; i -= 1) {
      const beat = list[i]
      if (!beat || beat.kind !== 'dialogue') continue
      const matched = lookupActorRecord(beat.speakerId || '', beat.speakerName || '')
      const key = matched?.actorId || String(beat.speakerId || beat.speakerName || '').trim()
      addSpeaker(beat.speakerId, beat.speakerName, normalizeEmotion(beat.emotion), beat.portrait, Boolean(currentSpeakerKey && key === currentSpeakerKey))
    }

    // 2. If narration mentions a known cast NPC (e.g. opening beat of a new round), keep them visible.
    if (seen.size === 0 && current && current.kind === 'narration' && npcIndex.value.npcList.length) {
      for (let i = idx; i >= 0 && seen.size < maxVisibleActors; i -= 1) {
        const text = list[i]?.text || ''
        if (!text) continue
        for (const npc of npcIndex.value.npcList) {
          if (npc.displayName.length >= 2 && text.includes(npc.displayName)) {
            addSpeaker(npc.actorId, npc.displayName, 'neutral', npc.portrait, false)
            if (seen.size >= maxVisibleActors) break
          }
        }
      }
    }

    // 3. Cross-round scene persistence: if a new round begins with narration beats before
    //    the co-scene character replies, keep the latest committed scene speaker(s) on stage.
    if (seen.size === 0 && options.logEntries?.value?.length) {
      const entries = options.logEntries.value
      const currentRound = current?.round
      let scannedRounds = 0
      for (let eIdx = entries.length - 1; eIdx >= 0 && scannedRounds < 3 && seen.size < maxVisibleActors; eIdx -= 1) {
        const entry = entries[eIdx]
        if (!entry) continue
        if (currentRound !== undefined && Number(entry.round) === currentRound && list.length > 0) {
          continue
        }
        scannedRounds += 1
        const story = pickEntryStory(entry)
        if (!story?.segments?.length) continue
        for (let sIdx = story.segments.length - 1; sIdx >= 0 && seen.size < maxVisibleActors; sIdx -= 1) {
          const seg = story.segments[sIdx]
          if (!seg || seg.kind !== 'dialogue') continue
          addSpeaker(seg.speaker_id, seg.speaker_name, normalizeEmotion(seg.emotion), seg.portrait, false)
        }
        if (seen.size > 0) break
      }
    }

    // Preserve natural stage appearance order (reverse backward scan).
    return [...seen.values()].reverse()
  })

  const actors = computed<StageActorSpec[]>(() => {
    const speakers = visibleSpeakers.value
    if (!speakers.length) return []
    const key = options.gameKey.value
    const visualActors: Array<Omit<StageActorSpec, 'slot'>> = []

    for (const speaker of speakers) {
      const npc = lookupActorRecord(speaker.actorId, speaker.displayName)
      const displayName = npc?.displayName || speaker.displayName

      const standingPath = standingPortraitPath(key, npc?.standingPortrait)
      const standingUrl = standingPath ? ensurePathResolved(standingPath) : ''

      const expressions: Partial<Record<CanonicalEmotion, string>> = {}
      if (npc?.expressions) {
        for (const [emoKey, exprVal] of Object.entries(npc.expressions)) {
          const normalized = normalizeEmotion(emoKey)
          const path = typeof exprVal === 'string' ? exprVal : standingPortraitPath(key, exprVal)
          const url = path ? ensurePathResolved(path) : ''
          if (url) expressions[normalized] = url
        }
      }

      const avatarRef = npc?.portrait || speaker.portrait || null
      let resolvedAvatarUrl = ''
      if (isExplicitCustomAvatar(avatarRef)) {
        const avatarPath = gamePortraitAssetPath(key, avatarRef)
        resolvedAvatarUrl = avatarPath
          ? ensurePathResolved(avatarPath)
          : (avatarRef?.url ? ensurePathResolved(avatarRef.url.trim()) : '')
      }

      if (npc?.live2dUrl) {
        visualActors.push({
          actorId: speaker.actorId,
          displayName,
          modelKind: 'live2d',
          baseUrl: npc.live2dUrl,
          fallbackPortraitUrl: standingUrl || resolvedAvatarUrl || undefined,
          expressions: Object.keys(expressions).length ? expressions : undefined,
          emotion: speaker.emotion,
          isSpeaking: speaker.isSpeaking,
          live2dControls: npc.live2dControls,
        })
        continue
      }

      if (standingUrl) {
        visualActors.push({
          actorId: speaker.actorId,
          displayName,
          modelKind: 'standing_portrait',
          baseUrl: standingUrl,
          expressions: Object.keys(expressions).length ? expressions : undefined,
          emotion: speaker.emotion,
          isSpeaking: speaker.isSpeaking,
        })
        continue
      }

      if (resolvedAvatarUrl) {
        visualActors.push({
          actorId: speaker.actorId,
          displayName,
          modelKind: 'avatar_card',
          baseUrl: resolvedAvatarUrl,
          emotion: speaker.emotion,
          isSpeaking: speaker.isSpeaking,
        })
      }
    }

    if (!visualActors.length) return []
    const slots = assignStageSlots(visualActors.length)
    return visualActors.map((actor, idx) => ({
      ...actor,
      slot: slots[idx] ?? 'center',
    }))
  })

  const activeSpeakerNpcId = computed(() =>
    visibleSpeakers.value.find((speaker) => speaker.isSpeaking)?.actorId || '',
  )

  watch(
    () => options.gameKey.value,
    () => {
      revokeAllBlobs()
      resolvedUrls.value = {}
    },
  )

  onBeforeUnmount(() => {
    disposed = true
    revokeAllBlobs()
  })

  return {
    actors,
    visibleSpeakers,
    activeSpeakerNpcId,
  }
}
