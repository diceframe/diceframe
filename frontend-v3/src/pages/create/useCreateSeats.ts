import { nextTick } from 'vue'
import { charactersApi } from '@/api/endpoints'
import { fileToRawBase64 } from '@/lib/browser'
import type { CharacterCard } from '@/api/types'
import type { RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { finalizeAuthoritativeCharacter } from '@/features/rulesets/builderHelper'
import { attachAiSeatSettings } from '@/features/create/createAiSeat'
import {
  buildSeatPlayerPayload,
  canonicalHasCompatibleRule,
  cardHasCompatibleAuth,
  hydrateSeatFromCard,
} from '@/features/create/createDraftStorage'
import { cardControlAt, cycleCardControl, defaultCardControl, removeCardControl, syncCardControls } from '@/features/create/cardControl'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import type { PartyDraft } from './CreatePartyStep.vue'
import type { CreateWizardState } from './useCreateWizardState'

export function seatNeedsCardReview(
  seat: PartyDraft,
  activeRuleId: string,
  cards: CharacterCard[],
  disc: RuleBuilderDiscovery,
): boolean {
  if (!seat.card_id || seat.conversionDecision || canonicalHasCompatibleRule(seat.ruleset_character, activeRuleId)) return false
  const card = cards.find(c => String(c.card_id || c.id) === seat.card_id)
  if (!card) return false
  const mismatch = Boolean(card.rule_id && activeRuleId && String(card.rule_id) !== activeRuleId)
  return mismatch || (disc.supported && !cardHasCompatibleAuth(card, activeRuleId))
}

export interface CreateSeatsHooks {
  createGame: () => Promise<void>
}

export function useCreateSeats(state: CreateWizardState, hooks: CreateSeatsHooks) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  function syncPartyControls() {
    const normalized = syncCardControls(state.party.value.length, state.party.value.map(s => s.control))
    state.party.value.forEach((seat, idx) => { seat.control = normalized[idx]! })
  }

  function cardNeedsReview(seat: PartyDraft, disc: RuleBuilderDiscovery): boolean {
    return seatNeedsCardReview(seat, state.selectedRuleId.value, state.cards.value, disc)
  }

  function updateSeat(index: number, patch: Partial<PartyDraft>) {
    if (state.party.value[index]) Object.assign(state.party.value[index], patch)
  }

  async function refreshCardsList() {
    try { state.cards.value = (await charactersApi.listCards()).cards || [] } catch { /* ignore */ }
  }

  function addSeat() {
    const preset_id = state.requiresAuthoritativeRule.value ? state.ruleBuilder.value.quickPresets[0]?.id : undefined
    state.party.value.push({ id: `seat-${Date.now().toString(36)}`, character_name: '', race: '', class: '', background: '', ...(preset_id ? { preset_id } : {}), control: defaultCardControl(state.party.value.length) })
    syncPartyControls()
  }

  function removeSeat(index: number) {
    if (state.party.value.length <= 1 || index < 0 || index >= state.party.value.length) return
    const nextControls = removeCardControl(state.party.value.map(s => s.control), index)
    state.party.value.splice(index, 1)
    state.party.value.forEach((seat, i) => { seat.control = nextControls[i]! })
  }

  function cycleSeatControl(index: number) {
    const nextControls = cycleCardControl(state.party.value.map(s => s.control), index)
    state.party.value.forEach((seat, i) => { seat.control = nextControls[i]! })
  }

  function openReviewForSeat(index: number, pendingCreate = false) {
    const seat = state.party.value[index]
    if (!seat) return
    const card = seat.card_id ? state.cards.value.find(c => String(c.card_id || c.id) === seat.card_id) : null
    state.reviewModal.value = { open: true, seatIndex: index, sourceRuleName: String(card?.rule_name || card?.rule_id || t('unboundRule')), pendingCreate }
  }

  function applyCardToSeat(index: number, cardId: string) {
    const seat = state.party.value[index]
    if (!seat) return
    const card = state.cards.value.find(c => String(c.card_id || c.id) === cardId)
    seat.card_id = cardId || undefined
    seat.conversionDecision = undefined
    if (!card) return
    hydrateSeatFromCard(seat, card, state.selectedRuleId.value)
    if (cardNeedsReview(seat, state.ruleBuilder.value)) openReviewForSeat(index, false)
  }

  function onReviewConvert(presetId: string) {
    const { seatIndex, pendingCreate } = state.reviewModal.value
    if (seatIndex >= 0 && state.party.value[seatIndex]) {
      state.party.value[seatIndex].preset_id = presetId
      state.party.value[seatIndex].conversionDecision = 'preset'
    }
    state.reviewModal.value.open = false
    if (pendingCreate) void hooks.createGame()
  }

  function onReviewKeep() {
    const { seatIndex, pendingCreate } = state.reviewModal.value
    if (seatIndex >= 0 && state.party.value[seatIndex]) state.party.value[seatIndex].conversionDecision = 'keep'
    state.reviewModal.value.open = false
    if (pendingCreate) void hooks.createGame()
  }

  async function onReviewOpenBuilder() {
    const idx = state.reviewModal.value.seatIndex
    state.reviewModal.value.open = false
    state.step.value = 2
    await nextTick()
    if (idx >= 0) state.partyStepRef.value?.openSeatEditor(idx, 'builder')
  }

  async function handleImportStCard(file: File) {
    try {
      const res = await charactersApi.importCards({
        file_name: file.name,
        file_data: await fileToRawBase64(file),
        target: 'character_card',
        include_character_book: state.importEmbeddedLore.value,
        ...(state.launchMode.value === 'template' && state.selectedWorldId.value ? { world_id: state.selectedWorldId.value } : {}),
      })
      state.cards.value = (await charactersApi.listCards()).cards || []
      const first = res.card || res.cards?.[0]
      if (first) {
        const nextIdx = state.party.value.length
        const nextSeat: PartyDraft = { id: `seat-${Date.now().toString(36)}`, character_name: file.name.replace(/\.[^.]+$/, ''), race: '', class: '', background: '', card_id: String(first.card_id || first.id || ''), control: defaultCardControl(nextIdx) }
        hydrateSeatFromCard(nextSeat, first, state.selectedRuleId.value)
        state.party.value.push(nextSeat)
        syncPartyControls()
        if (cardNeedsReview(state.party.value[nextIdx]!, state.ruleBuilder.value)) openReviewForSeat(nextIdx, false)
      }
      toast.success(t('importSuccess'))
    } catch (err) { toast.error(errorMessage(err)) }
  }

  async function buildPlayersPayload(disc: RuleBuilderDiscovery): Promise<Array<Record<string, unknown>> | null> {
    const filled = state.party.value.filter(p => p.character_name.trim() || p.card_id || p.preset_id)
    const seats: PartyDraft[] = filled.length ? filled : [{ id: 'default-1', character_name: t('player'), race: '', class: '', background: '', control: defaultCardControl(0) }]
    const controls = syncCardControls(seats.length, seats.map(s => s.control))
    const out: Array<Record<string, unknown>> = []
    for (let idx = 0; idx < seats.length; idx += 1) {
      const p = seats[idx]!
      const control = cardControlAt(controls, idx)
      const charName = p.character_name.trim() || `${t('player')} ${idx + 1}`
      const matchedCard = p.card_id ? state.cards.value.find(c => String(c.card_id || c.id) === p.card_id) : null
      const hasAuth = canonicalHasCompatibleRule(p.ruleset_character, state.selectedRuleId.value) || cardHasCompatibleAuth(matchedCard, state.selectedRuleId.value)
      const requiresAuth = disc.supported && !disc.genericChoices
      const hasPresetPath = Boolean(p.preset_id) && (!p.card_id || p.conversionDecision === 'preset')
      if (p.card_id && !hasAuth && disc.supported && !p.conversionDecision) {
        const partyIdx = state.party.value.findIndex(item => item.id === p.id)
        if (partyIdx >= 0) { state.step.value = 2; openReviewForSeat(partyIdx, true); return null }
      }
      if (requiresAuth && !hasAuth && !hasPresetPath) {
        const partyIdx = Math.max(0, state.party.value.findIndex(item => item.id === p.id))
        state.step.value = 2
        openReviewForSeat(partyIdx, true)
        return null
      }
      const shouldFinalize = disc.supported && hasPresetPath && !canonicalHasCompatibleRule(p.ruleset_character, state.selectedRuleId.value)
      if (shouldFinalize && p.preset_id) {
        const ctxId = state.creationPreview?.builderContextId?.value || undefined
        const finalized = await finalizeAuthoritativeCharacter(state.selectedRuleId.value, disc, {
          presetId: p.preset_id,
          name: charName,
          background: p.background.trim(),
          language: state.gameLanguage.value,
          ...(ctxId ? { contextId: ctxId } : {}),
        })
        if (finalized) { out.push({ ...attachAiSeatSettings(finalized, p.ai_seat, control), character_name: charName, ...(p.portrait ? { portrait: p.portrait } : {}), control }); continue }
      }
      out.push(buildSeatPlayerPayload(p, matchedCard, state.selectedRuleId.value, control, charName))
    }
    return out
  }

  return {
    syncPartyControls,
    cardNeedsReview,
    updateSeat,
    refreshCardsList,
    addSeat,
    removeSeat,
    cycleSeatControl,
    openReviewForSeat,
    applyCardToSeat,
    onReviewConvert,
    onReviewKeep,
    onReviewOpenBuilder,
    handleImportStCard,
    buildPlayersPayload,
  }
}
