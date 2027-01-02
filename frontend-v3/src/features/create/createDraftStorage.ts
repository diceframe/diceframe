import type { GeneratedWorldLoreEntry, GeneratedWorldResponse } from '@/api/modules/generation'
import type { CharacterCard, CharacterPortrait, LorebookCard } from '@/api/types'
import type { LorebookPolicy } from '@/pages/create/CreateCatalogPickers.vue'
import type { PartyDraft } from '@/pages/create/CreatePartyStep.vue'
import type { GeneratedWorldPreview } from '@/pages/create/CreateStep1World.vue'
import { characterBackstoryOf, withRulesetBackstory } from '@/features/rulesets/builderHelper'
import { PERSONA_SLOTS, personaProfileOf, personaProfilePayload } from '@/pages/characters/personaProfile'
import { attachAiSeatSettings } from '@/features/create/createAiSeat'
import { serializeInitialCast, type InitialCastDraft } from '@/features/gal/initialCast'

export const CREATE_DRAFT_KEY = 'df_v3_create_wizard_draft_v2'

export interface CreateDraftData {
  step?: 1 | 2 | 3
  launchMode?: 'template' | 'custom' | 'adventure' | 'seed'
  selectedWorldId?: string
  adventureWorldId?: string
  templateWorldName?: string
  templateWorldDesc?: string
  customWorldName?: string
  customWorldDesc?: string
  generatedWorldId?: string
  adventureSelectedKey?: string
  adventureWorldName?: string
  adventureWorldDesc?: string
  selectedRuleId?: string
  lorebookPolicy?: LorebookPolicy
  selectedLorebookIds?: string[]
  gameLanguage?: string
  difficulty?: 'easy' | 'standard' | 'hard'
  narrativePerspective?: 'auto' | 'immersive' | 'third_person'
  storyMode?: 'prose' | 'dialogue'
  gmStyleFollowWorld?: boolean
  gmTone?: string
  gmVerbosity?: string
  gmPace?: string
  gmCustomInstructions?: string
  soloMode?: boolean
  playerRollMode?: string
  openRoom?: boolean
  mapBackgroundChoice?: string
  party?: PartyDraft[]
  initialCast?: InitialCastDraft[]
}

export function loadCreateWizardDraft(): CreateDraftData | null {
  try {
    const raw = localStorage.getItem(CREATE_DRAFT_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as unknown
    return parsed && typeof parsed === 'object' ? (parsed as CreateDraftData) : null
  } catch {
    return null
  }
}

export function saveCreateWizardDraft(draft: CreateDraftData): void {
  try {
    localStorage.setItem(CREATE_DRAFT_KEY, JSON.stringify(draft))
  } catch { /* ignore */ }
}

export function clearCreateWizardDraft(): void {
  try {
    localStorage.removeItem(CREATE_DRAFT_KEY)
  } catch { /* ignore */ }
}

export function extractGeneratedWorldResult(res: GeneratedWorldResponse): {
  worldId: string
  worldName: string
  combinedDesc: string
  preview: GeneratedWorldPreview
} {
  const draftWorld = res.draft?.world
  const draftFields = draftWorld?.fields
  const w = res.world || {}
  const worldId = String(res.world_id || draftWorld?.world_id || w.world_id || w.id || '')
  const worldName = String(res.world_name || draftWorld?.name || w.world_name || w.name || '').trim()
  const description = String(res.description || draftWorld?.description || res.world_description || w.description || '').trim()
  const worldSetting = String(draftFields?.world_setting || '').trim()
  const starterScene = String(res.starter_scene || draftFields?.starter_scene || res.opening_prompt || '').trim()
  const entries = (res.draft?.lorebook?.entries || []) as GeneratedWorldLoreEntry[]
  const combinedDesc = [description, worldSetting, starterScene]
    .filter((part, idx, arr) => Boolean(part) && arr.indexOf(part) === idx)
    .join('\n\n')
  return {
    worldId,
    worldName,
    combinedDesc,
    preview: {
      worldId,
      worldName: worldName || worldId,
      description,
      worldSetting,
      starterScene,
      lorebookCount: Number(res.lorebook_count ?? entries.length) || entries.length,
      entries,
    },
  }
}

export function cardHasCompatibleAuth(card: CharacterCard | null | undefined, activeRuleId: string): boolean {
  if (!card) return false
  const canonical = (card as Record<string, unknown>).ruleset_character
  return canonicalHasCompatibleRule(canonical, activeRuleId)
}

export function canonicalHasCompatibleRule(canonical: unknown, activeRuleId: string): boolean {
  if (!canonical || typeof canonical !== 'object' || Array.isArray(canonical)) return false
  const binding = (canonical as Record<string, unknown>).rule_binding as Record<string, unknown> | undefined
  if (binding?.rule_id && activeRuleId && String(binding.rule_id) !== activeRuleId) return false
  return true
}

function normalizeSkillsFromRaw(raw: unknown): Array<{ name: string; value: number | string; effect?: string }> {
  if (Array.isArray(raw)) {
    return raw.map((item) => {
      if (typeof item === 'string') return { name: item, value: 0 }
      const obj = (item && typeof item === 'object' ? item : {}) as Record<string, unknown>
      return {
        name: String(obj.name || ''),
        value: typeof obj.value === 'number' || typeof obj.value === 'string' ? obj.value : 0,
        ...(obj.effect ? { effect: String(obj.effect) } : {}),
      }
    }).filter(s => s.name.trim())
  }
  if (raw && typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>).map(([name, val]) => ({
      name,
      value: typeof val === 'number' || typeof val === 'string' ? val : 0,
    }))
  }
  return []
}

function normalizeAttributesFromRaw(raw: unknown): Record<string, number> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
  const out: Record<string, number> = {}
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    const n = Number(v)
    if (k.trim() && Number.isFinite(n)) out[k.trim()] = n
  }
  return out
}

export function hydrateSeatFromCard(seat: PartyDraft, card: CharacterCard, activeRuleId: string): void {
  const rec = card as unknown as Record<string, unknown>
  const identity = (rec.identity && typeof rec.identity === 'object' ? rec.identity : {}) as Record<string, unknown>
  seat.character_name = card.character_name || seat.character_name
  seat.race = String(card.race || identity.race || '')
  seat.class = String(card.class || identity.class || '')
  seat.background = characterBackstoryOf(rec)
  seat.level = Number(card.level ?? 1) || 1
  seat.hp = rec.hp !== undefined && rec.hp !== null ? Number(rec.hp) : ''
  seat.max_hp = rec.max_hp !== undefined && rec.max_hp !== null ? Number(rec.max_hp) : ''
  seat.portrait = (card.portrait && typeof card.portrait === 'object' ? { ...card.portrait } : null) as CharacterPortrait | null
  seat.attributes = normalizeAttributesFromRaw(card.attributes)
  seat.skills = normalizeSkillsFromRaw(card.skills)
  const canonical = rec.ruleset_character
  const hasCanonical = canonicalHasCompatibleRule(canonical, activeRuleId)
  seat.ruleset_character = hasCanonical
    ? JSON.parse(JSON.stringify(canonical)) as Record<string, unknown>
    : undefined
  const fields = personaProfileOf(card)
  const genericProfile = !hasCanonical ? personaProfilePayload(fields) : undefined
  seat.profile = genericProfile && PERSONA_SLOTS.some(slot => Boolean(fields[slot.key]?.trim()))
    ? genericProfile
    : undefined
}

/**
 * Inline backstory edits must reach the canonical profile for authoritative
 * seats; top-level `background` alone is replaced by the projected background
 * name on submission, so the edit would otherwise be dropped.
 */
export function syncSeatBackstory(
  seat: PartyDraft,
  activeRuleId: string,
  backstory: string,
  cards: CharacterCard[] = [],
): void {
  seat.background = backstory
  const own = seat.ruleset_character && typeof seat.ruleset_character === 'object' && !Array.isArray(seat.ruleset_character)
    ? seat.ruleset_character
    : undefined
  let canonical = own && canonicalHasCompatibleRule(own, activeRuleId) ? own : undefined
  if (!canonical && seat.card_id) {
    const card = cards.find(c => String(c.card_id || c.id) === seat.card_id)
    const cardCanonical = card ? (card as unknown as Record<string, unknown>).ruleset_character : undefined
    if (cardCanonical && typeof cardCanonical === 'object' && !Array.isArray(cardCanonical)
      && canonicalHasCompatibleRule(cardCanonical, activeRuleId)) {
      canonical = cardCanonical as Record<string, unknown>
    }
  }
  if (!canonical) return
  const next = withRulesetBackstory(canonical, backstory)
  if (next) seat.ruleset_character = next
}

export function buildSeatPlayerPayload(
  seat: PartyDraft,
  matchedCard: CharacterCard | null | undefined,
  activeRuleId: string,
  control: string,
  charName: string,
): Record<string, unknown> {
  const hasSeatAuth = canonicalHasCompatibleRule(seat.ruleset_character, activeRuleId)
  const hasCardAuth = cardHasCompatibleAuth(matchedCard, activeRuleId)
  const rulesetCharacter = hasSeatAuth
    ? seat.ruleset_character
    : hasCardAuth
      ? (matchedCard as Record<string, unknown>).ruleset_character
      : undefined
  const cleanedSkills = (seat.skills || [])
    .filter(s => String(s.name || '').trim())
    .map(s => ({
      name: String(s.name).trim(),
      value: s.value === '' ? 0 : (Number.isFinite(Number(s.value)) ? Number(s.value) : String(s.value)),
      ...(s.effect?.trim() ? { effect: s.effect.trim() } : {}),
    }))
  const hasAttrs = seat.attributes && Object.keys(seat.attributes).length > 0
  const hpNum = seat.hp !== undefined && seat.hp !== '' ? Number(seat.hp) : NaN
  const maxHpNum = seat.max_hp !== undefined && seat.max_hp !== '' ? Number(seat.max_hp) : NaN
  return attachAiSeatSettings({
    character_name: charName,
    race: seat.race.trim() || undefined,
    class: seat.class.trim() || undefined,
    background: seat.background.trim() || undefined,
    ...(seat.level && seat.level > 1 ? { level: seat.level } : {}),
    ...(Number.isFinite(hpNum) ? { hp: hpNum } : {}),
    ...(Number.isFinite(maxHpNum) ? { max_hp: maxHpNum } : {}),
    ...(seat.portrait ? { portrait: seat.portrait } : {}),
    ...(hasAttrs ? { attributes: seat.attributes } : {}),
    ...(cleanedSkills.length ? { skills: cleanedSkills } : {}),
    character_card_id: seat.card_id || undefined,
    ...(rulesetCharacter ? { ruleset_character: rulesetCharacter } : {}),
    ...(!rulesetCharacter && seat.profile && Object.values(seat.profile).some(Boolean) ? { profile: seat.profile } : {}),
    control,
  }, seat.ai_seat, control)
}

export function buildCanonicalBookBindings(
  selectedLorebookIds: string[],
  allLorebooks: LorebookCard[],
  worldLorebooks: LorebookCard[],
) {
  const pool = [...allLorebooks, ...worldLorebooks]
  return selectedLorebookIds.map((bookId, index) => {
    const book = pool.find(b => b.id === bookId)
    const ref = book?.ref && book.ref.source_kind && book.ref.source_id
      ? { ...book.ref, kind: 'lorebook', id: book.ref.id || bookId, digest: book.ref.digest || '' }
      : { source_kind: 'user', source_id: bookId, kind: 'lorebook', id: bookId, digest: '' }
    const isPrimary = Boolean(book?.primary) || index === 0
    return { ref, role: isPrimary ? 'primary' : 'runtime', order: isPrimary ? 100 : 110 + index }
  })
}

export interface BuildCreatePayloadInput {
  launchMode: 'template' | 'custom' | 'adventure'
  effectivePlayMode: 'free' | 'adventure' | 'gal'
  effectiveSolo: boolean
  nameTrim: string
  descTrim: string
  selectedRuleId: string
  selectedWorldId: string
  generatedWorldId: string
  lorebookPolicy: LorebookPolicy
  hasExcludedDefaultLore?: boolean
  bookBindings: ReturnType<typeof buildCanonicalBookBindings>
  adventureBinding: { adventure_id: string; adventure_source_kind: string; adventure_source_id: string }
  moduleWorldApplies: boolean
  moduleWorldId: string
  adventureName?: string
  adventureSummary?: string
  recommendedWorldInstalled: boolean
  recommendedWorldId: string
  gameLanguage: string
  difficulty: 'easy' | 'standard' | 'hard'
  narrativePerspective: 'auto' | 'immersive' | 'third_person'
  storyMode: 'prose' | 'dialogue'
  supportsAdvancement: boolean
  advancementMode: 'milestone' | 'xp'
  advancementAuthority: 'ai_gm' | 'gm'
  gmStyleFollowWorld: boolean
  gmTone: string
  gmVerbosity: string
  gmPace: string
  gmCustomInstructions: string
  openRoom: boolean
  roomPassword: string
  mapBackground: unknown
  players: Array<Record<string, unknown>>
  initialCast?: InitialCastDraft[]
}

export function buildCreateGamePayload(input: BuildCreatePayloadInput): Record<string, unknown> {
  const payload: Record<string, unknown> = {
    game_name: input.nameTrim,
    world_name: input.nameTrim,
    description: input.descTrim || undefined,
    opening_prompt: input.descTrim || undefined,
    rule_id: input.selectedRuleId,
    play_mode: input.effectivePlayMode,
    ...(input.launchMode === 'adventure' ? input.adventureBinding : {}),
    language: input.gameLanguage,
    difficulty: input.difficulty,
    narrative_perspective: input.narrativePerspective,
    story_mode: input.storyMode,
    advancement_mode: input.supportsAdvancement ? input.advancementMode : 'milestone',
    advancement_authority: input.supportsAdvancement ? input.advancementAuthority : 'ai_gm',
    gm_style_override: input.gmStyleFollowWorld
      ? null
      : {
          tone: input.gmTone,
          verbosity: input.gmVerbosity || 'normal',
          pace: input.gmPace || 'normal',
          custom_instructions: input.gmCustomInstructions,
        },
    solo: input.effectiveSolo,
    solo_mode: input.effectiveSolo,
    room_password: input.effectiveSolo ? undefined : (input.openRoom ? '' : (input.roomPassword || null)),
    map_background: input.mapBackground,
    players: input.players,
    character_name: input.players[0]?.character_name || undefined,
    character_card_id: input.players[0]?.character_card_id || undefined,
  }

  if (input.launchMode === 'adventure') {
    if (input.moduleWorldApplies) {
      payload.world_id = input.moduleWorldId
      payload.custom_world = true
      payload.world_name = input.adventureName || input.nameTrim
      if (!input.descTrim && input.adventureSummary) payload.description = input.adventureSummary
      if (input.lorebookPolicy === 'custom' && input.bookBindings.length) payload.book_bindings = input.bookBindings
      else if (input.lorebookPolicy === 'blank') payload.blank_lorebook = true
    } else {
      payload.world_id = input.recommendedWorldInstalled ? input.recommendedWorldId : input.selectedWorldId
      if (input.lorebookPolicy === 'blank') {
        payload.create_lorebook = true
        payload.blank_lorebook = true
      } else {
        payload.create_lorebook = false
        if (
          (input.lorebookPolicy === 'custom' && input.bookBindings.length)
          || (input.lorebookPolicy === 'world_default' && input.hasExcludedDefaultLore)
        ) {
          payload.book_bindings = input.bookBindings
        }
      }
    }
  } else if (input.launchMode === 'template' && input.selectedWorldId) {
    if (input.lorebookPolicy === 'blank') {
      const blankId = `${input.selectedWorldId}_blank_${Date.now()}`
      Object.assign(payload, {
        source_world_id: input.selectedWorldId,
        world_id: blankId,
        create_lorebook: true,
        blank_lorebook: true,
        world_ref: { source_kind: 'world', source_id: blankId, kind: 'world', id: blankId, digest: '' },
      })
    } else {
      payload.world_id = input.selectedWorldId
      payload.create_lorebook = false
      if (input.lorebookPolicy === 'custom' || (input.lorebookPolicy === 'world_default' && input.hasExcludedDefaultLore)) {
        payload.book_bindings = input.bookBindings
      }
    }
  } else if (input.launchMode === 'custom' && input.generatedWorldId) {
    payload.world_id = input.generatedWorldId
    if (input.lorebookPolicy === 'blank') {
      payload.create_lorebook = true
      payload.blank_lorebook = true
    } else {
      payload.create_lorebook = false
      if (
        (input.lorebookPolicy === 'custom' && input.bookBindings.length)
        || (input.lorebookPolicy === 'world_default' && input.hasExcludedDefaultLore)
      ) {
        payload.book_bindings = input.bookBindings
      }
    }
  } else {
    payload.world_id = `custom_${Date.now()}`
    payload.custom_world = true
    payload.create_lorebook = false
    if (input.lorebookPolicy === 'custom' && input.bookBindings.length) payload.book_bindings = input.bookBindings
    else payload.blank_lorebook = true
  }

  const serializedCast = input.initialCast?.length ? serializeInitialCast(input.initialCast) : []
  if (serializedCast.length) {
    payload.initial_cast = serializedCast
  }

  return payload
}
