import type { CharacterCard, LorebookCard } from '@/api/types'
import type { LorebookPolicy } from '@/pages/create/CreateCatalogPickers.vue'
import type { PartyDraft } from '@/pages/create/CreatePartyStep.vue'

export const CREATE_DRAFT_KEY = 'df_v3_create_wizard_draft_v2'

export interface CreateDraftData {
  step?: 1 | 2 | 3
  launchMode?: 'template' | 'custom' | 'adventure' | 'seed'
  selectedWorldId?: string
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
  openRoom?: boolean
  mapBackgroundChoice?: string
  party?: PartyDraft[]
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

export function cardHasCompatibleAuth(card: CharacterCard | null | undefined, activeRuleId: string): boolean {
  if (!card) return false
  const canonical = (card as Record<string, unknown>).ruleset_character
  if (!canonical || typeof canonical !== 'object' || Array.isArray(canonical)) return false
  const binding = (canonical as Record<string, unknown>).rule_binding as Record<string, unknown> | undefined
  if (binding?.rule_id && activeRuleId && String(binding.rule_id) !== activeRuleId) return false
  return true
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
    difficulty: input.difficulty === 'easy' ? '轻松' : input.difficulty === 'hard' ? '硬核' : '标准',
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
    } else {
      payload.world_id = input.recommendedWorldInstalled ? input.recommendedWorldId : input.selectedWorldId
      payload.create_lorebook = false
      if (input.lorebookPolicy === 'custom' && input.bookBindings.length) payload.book_bindings = input.bookBindings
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
      if (input.lorebookPolicy === 'custom') payload.book_bindings = input.bookBindings
    }
  } else if (input.launchMode === 'custom' && input.generatedWorldId) {
    payload.world_id = input.generatedWorldId
    payload.create_lorebook = false
    if (input.lorebookPolicy === 'custom' && input.bookBindings.length) payload.book_bindings = input.bookBindings
  } else {
    payload.world_id = `custom_${Date.now()}`
    payload.custom_world = true
    payload.create_lorebook = false
    if (input.lorebookPolicy === 'custom' && input.bookBindings.length) payload.book_bindings = input.bookBindings
    else payload.blank_lorebook = true
  }

  return payload
}
