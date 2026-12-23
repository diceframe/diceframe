<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch, type WatchStopHandle } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, BookmarkPlus, ShieldCheck } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import CharacterSheetForm, { type CharacterFormDraft, type RuleAttrSpec } from '@/components/character/CharacterSheetForm.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import LocalCardVaultPanel from '@/pages/characters/LocalCardVaultPanel.vue'
import CreateCardReviewModal from '@/pages/create/CreateCardReviewModal.vue'
import JoinBuilderLauncher from './JoinBuilderLauncher.vue'
import JoinPartySidebar from './JoinPartySidebar.vue'
import JoinReturningCard from './JoinReturningCard.vue'
import {
  ROOM_TOKEN_REJECTED_EVENT,
  api,
  currentBackendUrl,
  errorMessage,
  getRoomToken,
  getSeatToken,
  hasAccessToken,
  retryOnRateLimit,
  setCurrentGameKey,
  storeRoomToken,
  storeSeatToken,
} from '@/api/client'
import { gamesApi } from '@/api/endpoints'
import type { CharacterCard, GameDetail, PlayerSeat } from '@/api/types'
import { cardHasCompatibleAuth } from '@/features/create/createDraftStorage'
import { buildJoinPlayerPayload, cardKeyOf, extractSeatTokenInput, normalizeRuleAttributes, seedDefaultAttributes, withJoinBackstory } from '@/features/player/joinHelpers'
import { characterBackstoryOf, discoverRuleBuilder, finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'
import { useThemeState } from '@/lib/theme'
import { activePeerGameClient } from '@/peer/game/bridge'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { useToastStore } from '@/stores/useToastStore'
import { isStoredPlayerMember } from '@/utils/joinIdentity'
import { listLocalCards, saveLocalCard } from '@/utils/localCardVault'

const route = useRoute()
const router = useRouter()
const { locale, t, options: localeOptions } = useAppLocale()
const showEyebrow = computed(() => locale.value === 'zh-CN' || locale.value === 'ja')
const { previews } = useThemeState()
const toast = useToastStore()
const peerSession = usePeerSessionStore()

const gameKey = ref(String(route.query.game || ''))
const seatToken = ref(String(route.query.seat || route.query.token || ''))
const roomPassword = ref('')
const needRoomPassword = ref(false)
const returningUserId = ref('')
const peerRestoring = ref(false)
const game = ref<GameDetail | null>(null)
const party = ref<PlayerSeat[]>([])
const serverCards = ref<CharacterCard[]>([])
const localVaultCards = ref<CharacterCard[]>([])
const ruleAttributes = ref<RuleAttrSpec[]>([])
const attributeBudget = ref(0)
const ruleBuilder = ref<RuleBuilderDiscovery>({ supported: false, quickPresets: [], genericChoices: null })
const selectedPresetId = ref('')
const selectedCardId = ref('')
const authBuilderOpen = ref(false)
const builtAuthoritativeChar = ref<Record<string, unknown> | null>(null)
const cardConversionDecision = ref<'preset' | 'keep' | ''>('')
const reviewModalOpen = ref(false)
const reviewSourceRule = ref('')
const reviewPendingJoin = ref(false)
const vaultPanelRef = ref<InstanceType<typeof LocalCardVaultPanel> | null>(null)

const draft = ref<CharacterFormDraft>({
  character_name: '', race: '', class: '', level: 1, hp: '', max_hp: '',
  background: '', portrait: null, attributes: {}, skills: [{ name: '', value: '' }],
})

const loading = ref(false)
const joining = ref(false)
const errMsg = ref('')
let stopPeerWatch: WatchStopHandle | null = null

const isPeerJoin = computed(() => route.query.peer === '1')
const isExternalShareGuest = computed(() =>
  !hasAccessToken()
  && (route.query.share === '1' || route.query.share === 'true' || route.query.share === 'yes' || isPeerJoin.value),
)
const allCards = computed<CharacterCard[]>(() => [...localVaultCards.value, ...serverCards.value])
const returningSeat = computed<PlayerSeat | null>(() =>
  returningUserId.value ? (party.value.find(p => p.user_id === returningUserId.value) || null) : null,
)
const ruleId = computed(() => String(game.value?.rule_id || ''))
const rulesetRuntimeId = computed(() => String((game.value?.ruleset_runtime as { id?: string } | undefined)?.id || ''))
const ruleDisplayName = computed(() => String(game.value?.rule_name || game.value?.rule_id || ''))
const hasAuthoritativeBuilder = computed(() => Boolean(ruleId.value && ruleBuilder.value.supported && !ruleBuilder.value.genericChoices))
const canJoin = computed(() =>
  Boolean(gameKey.value.trim()) && (Boolean(seatToken.value.trim()) || Boolean(draft.value.character_name.trim())),
)

function refreshLocalVaultList() {
  localVaultCards.value = listLocalCards().map(card => ({ ...card, source: 'local_vault' }))
}

async function loadGameCards(key: string) {
  try { serverCards.value = (await gamesApi.characterCards(key)).cards || [] } catch { serverCards.value = [] }
}

async function loadRoom() {
  const key = gameKey.value.trim()
  if (!key) return
  loading.value = true
  errMsg.value = ''
  try {
    const detail = await gamesApi.detail(key)
    game.value = detail
    if (Boolean((detail as unknown as Record<string, unknown>).has_room_password) && !getRoomToken(key)) {
      if (route.query.notice === 'room') errMsg.value = t('roomAccessExpired')
      needRoomPassword.value = true
      party.value = []
      return
    }
    needRoomPassword.value = false
    const [charsRes] = await Promise.allSettled([gamesApi.characters(key), loadGameCards(key)])
    refreshLocalVaultList()
    if (charsRes.status === 'fulfilled') {
      const rec = charsRes.value as unknown as Record<string, unknown>
      party.value = charsRes.value.players || []
      const meta = (rec.rule_meta && typeof rec.rule_meta === 'object' ? rec.rule_meta : {}) as Record<string, unknown>
      ruleAttributes.value = normalizeRuleAttributes(rec.rule_attrs || rec.attributes || meta.attributes)
      attributeBudget.value = Number(rec.rule_attrs_total || rec.attribute_total || meta.attribute_points || 0)
      draft.value.attributes = seedDefaultAttributes(draft.value.attributes, ruleAttributes.value)
    }
    const storedUid = localStorage.getItem(`trpg_play_user_${key}`) || ''
    returningUserId.value = storedUid && (isStoredPlayerMember(detail, storedUid) || party.value.some(p => p.user_id === storedUid)) ? storedUid : ''
    if (detail.rule_id) {
      ruleBuilder.value = await discoverRuleBuilder(detail.rule_id, locale.value)
      if (hasAuthoritativeBuilder.value && !builtAuthoritativeChar.value && !selectedCardId.value && !selectedPresetId.value && ruleBuilder.value.quickPresets.length) {
        selectedPresetId.value = ruleBuilder.value.quickPresets[0]!.id
      }
    }
  } catch (err) { errMsg.value = errorMessage(err) } finally { loading.value = false }
}

async function unlockRoomPassword() {
  const key = gameKey.value.trim()
  if (!key || !roomPassword.value) return
  joining.value = true
  errMsg.value = ''
  try {
    const pw = await gamesApi.verifyRoomPassword(key, roomPassword.value)
    if (pw.room_token) storeRoomToken(key, pw.room_token)
    roomPassword.value = ''
    needRoomPassword.value = false
    await loadRoom()
    if (seatToken.value.trim() && !needRoomPassword.value) await joinTable()
  } catch (err) { errMsg.value = errorMessage(err) } finally { joining.value = false }
}

function applySharedCard(cardId: string) {
  selectedCardId.value = cardId
  cardConversionDecision.value = ''
  const card = allCards.value.find(c => cardKeyOf(c) === cardId)
  if (!card) return
  draft.value.character_name = card.character_name || draft.value.character_name
  draft.value.race = card.race || ''
  draft.value.class = card.class || ''
  draft.value.background = characterBackstoryOf(card as unknown as Record<string, unknown>)
  draft.value.portrait = card.portrait || null
  if (card.attributes && typeof card.attributes === 'object') draft.value.attributes = { ...draft.value.attributes, ...(card.attributes as Record<string, number>) }
  if (Array.isArray(card.skills) && card.skills.length) {
    draft.value.skills = card.skills.map(s => (typeof s === 'string' ? { name: s, value: '' } : { name: s.name || '', value: s.value ?? '', effect: s.effect || '' }))
  }
  const cardRule = String(card.rule_id || '').trim()
  const mismatch = Boolean(cardRule && ruleId.value && cardRule !== ruleId.value)
  if (mismatch || (ruleBuilder.value.supported && !cardHasCompatibleAuth(card, ruleId.value))) {
    reviewSourceRule.value = String(card.rule_name || card.rule_id || t('unboundRule'))
    reviewPendingJoin.value = false
    reviewModalOpen.value = true
  }
}

function saveDraftToVault() {
  try {
    saveLocalCard({
      character_name: draft.value.character_name.trim() || t('player'),
      race: draft.value.race,
      class: draft.value.class,
      background: draft.value.background,
      attributes: { ...draft.value.attributes },
      skills: draft.value.skills.filter(s => s.name.trim()).map(s => ({ name: s.name.trim(), value: s.value === '' ? 0 : Number(s.value), ...(s.effect?.trim() ? { effect: s.effect.trim() } : {}) })),
      portrait: draft.value.portrait || undefined,
      ...(ruleId.value ? { rule_id: ruleId.value } : {}),
      ...(ruleDisplayName.value ? { rule_name: ruleDisplayName.value } : {}),
    })
    refreshLocalVaultList()
    vaultPanelRef.value?.reload()
    toast.success(t('savedToLocalVault'))
  } catch (err) { toast.error(errorMessage(err)) }
}

function onReviewConvert(presetId: string) {
  selectedPresetId.value = presetId
  cardConversionDecision.value = 'preset'
  reviewModalOpen.value = false
  if (reviewPendingJoin.value) void joinTable()
}

function onReviewKeep() {
  cardConversionDecision.value = 'keep'
  selectedPresetId.value = ''
  reviewModalOpen.value = false
  if (reviewPendingJoin.value) void joinTable()
}

function playRouteQuery(key: string, userId?: string): Record<string, string> {
  return { game: key, ...(userId ? { user: userId } : {}), share: '1', ...(isPeerJoin.value ? { peer: '1' } : {}) }
}

function reenterTable() {
  const key = gameKey.value.trim()
  if (!key || !returningUserId.value) return
  setCurrentGameKey(key)
  void router.push({ name: 'play', query: playRouteQuery(key, returningUserId.value) })
}

function onAuthBuilderSubmit(built: Record<string, unknown>, _options?: { targetLevel?: number }) {
  builtAuthoritativeChar.value = built
  selectedPresetId.value = ''
  selectedCardId.value = ''
  draft.value.character_name = String(built.character_name || draft.value.character_name || '')
  draft.value.race = String(built.race || draft.value.race || '')
  draft.value.class = String(built.class || draft.value.class || '')
  draft.value.background = characterBackstoryOf(built)
  draft.value.level = Number(built.level || 1)
  if (built.hp !== undefined) draft.value.hp = Number(built.hp)
  if (built.max_hp !== undefined) draft.value.max_hp = Number(built.max_hp)
  if (built.portrait && typeof built.portrait === 'object') draft.value.portrait = built.portrait as CharacterFormDraft['portrait']
  if (built.attributes && typeof built.attributes === 'object') {
    draft.value.attributes = { ...(built.attributes as Record<string, number>) }
  }
  authBuilderOpen.value = false
  toast.success(t('createSeatAuthoritativeReady'))
}

async function joinTable() {
  const key = gameKey.value.trim()
  if (!key) return
  joining.value = true
  errMsg.value = ''
  try {
    let userId = ''
    const effectiveSeat = seatToken.value.trim() || getSeatToken(key)
    if (effectiveSeat && (seatToken.value.trim() || !draft.value.character_name.trim())) {
      storeSeatToken(key, effectiveSeat)
      try {
        const res = await retryOnRateLimit(() => gamesApi.claimSeatToken(key, effectiveSeat))
        userId = String(res.user_id || '')
        if (res.seat_token) storeSeatToken(key, res.seat_token)
      } catch (claimErr) {
        seatToken.value = ''
        storeSeatToken(key, '')
        throw claimErr
      }
    } else {
      const matchedCard = selectedCardId.value ? allCards.value.find(c => cardKeyOf(c) === selectedCardId.value) : null
      const hasAuth = Boolean(builtAuthoritativeChar.value && !selectedCardId.value) || cardHasCompatibleAuth(matchedCard, ruleId.value)
      const hasPresetPath = Boolean(selectedPresetId.value) && (!selectedCardId.value || cardConversionDecision.value === 'preset')
      if ((ruleBuilder.value.supported && selectedCardId.value && !hasAuth && !cardConversionDecision.value) || (hasAuthoritativeBuilder.value && !hasAuth && !hasPresetPath)) {
        reviewSourceRule.value = String(matchedCard?.rule_name || matchedCard?.rule_id || t('unboundRule'))
        reviewPendingJoin.value = true
        reviewModalOpen.value = true
        return
      }
      let payload = buildJoinPlayerPayload(draft.value, { selectedCardId: selectedCardId.value, matchedCard, hasCompatibleAuth: hasAuth })
      if (builtAuthoritativeChar.value && !selectedCardId.value) {
        payload = {
          ...withJoinBackstory(builtAuthoritativeChar.value, draft.value.background),
          character_name: draft.value.character_name.trim() || String(builtAuthoritativeChar.value.character_name || ''),
          portrait: draft.value.portrait || builtAuthoritativeChar.value.portrait || undefined,
          join_as_new: true,
        }
      } else {
        const shouldFinalize = ruleBuilder.value.supported && ruleId.value && Boolean(selectedPresetId.value) && (!selectedCardId.value || cardConversionDecision.value === 'preset')
        if (shouldFinalize) {
          const finalized = await finalizeAuthoritativeCharacter(ruleId.value, ruleBuilder.value, {
            presetId: selectedPresetId.value, name: draft.value.character_name.trim(), background: draft.value.background.trim(), language: locale.value,
          })
          if (finalized) payload = { ...finalized, character_name: draft.value.character_name.trim(), portrait: draft.value.portrait || undefined, join_as_new: true }
        }
      }
      const res = await gamesApi.joinAsPlayer(key, payload)
      userId = String(res.user_id || '')
      if (res.seat_token) storeSeatToken(key, res.seat_token)
    }
    if (userId) { try { localStorage.setItem(`trpg_play_user_${key}`, userId) } catch { /* ignore */ } }
    setCurrentGameKey(key)
    toast.success(t('enterGame'))
    void router.push({ name: 'play', query: playRouteQuery(key, userId || undefined) })
  } catch (err) { errMsg.value = errorMessage(err) } finally { joining.value = false }
}

async function handleClaimSeatFromSidebar(raw: string) {
  const extracted = extractSeatTokenInput(raw)
  if (!extracted) return
  seatToken.value = extracted
  await joinTable()
}

function onRoomTokenRejected(event: Event) {
  if ((event as CustomEvent<{ gameKey?: string }>).detail?.gameKey !== gameKey.value.trim()) return
  roomPassword.value = ''
  errMsg.value = t('roomAccessExpired')
  needRoomPassword.value = true
}

onMounted(async () => {
  window.addEventListener(ROOM_TOKEN_REJECTED_EVENT, onRoomTokenRejected)
  currentBackendUrl()

  const key = gameKey.value.trim()
  const rawSeat = String(route.query.seat || route.query.token || '')
  if (key && rawSeat) {
    storeSeatToken(key, rawSeat)
    seatToken.value = rawSeat
    const nextQuery = { ...route.query }
    delete nextQuery.seat
    delete nextQuery.token
    delete nextQuery.user
    void router.replace({ name: 'join', query: nextQuery })
  }

  if (isPeerJoin.value && !activePeerGameClient() && peerSession.hasPersistedSession()) {
    peerRestoring.value = true
    peerSession.restore(api)
    const savedGameKey = peerSession.gameKey || key
    if (!peerSession.isHost) {
      stopPeerWatch = watch(() => peerSession.state, async (next) => {
        if (next !== 'connected' && next !== 'error') return
        stopPeerWatch?.(); stopPeerWatch = null; peerRestoring.value = false
        if (next === 'connected') {
          await peerSession.rebindIdentity()
          setCurrentGameKey(savedGameKey)
          void router.replace({ name: 'play', query: { game: savedGameKey, ...(peerSession.actorId ? { user: peerSession.actorId } : {}), share: '1', peer: '1' } })
        } else { errMsg.value = peerSession.stateDetail || t('peerConnectionMissing') }
      }, { immediate: true })
    } else {
      peerRestoring.value = false
      setCurrentGameKey(savedGameKey)
      void router.replace({ name: 'play', query: { game: savedGameKey, peer: '1' } })
    }
    return
  }

  if (route.query.notice === 'seat') errMsg.value = t('seatTokenMissing')
  else if (route.query.notice === 'room') errMsg.value = t('roomAccessExpired')
  else if (route.query.user && !rawSeat) errMsg.value = t('seatLinkExpired')

  if (key) {
    await loadRoom()
    if (rawSeat && !needRoomPassword.value) await joinTable()
  }
})

onBeforeUnmount(() => {
  window.removeEventListener(ROOM_TOKEN_REJECTED_EVENT, onRoomTokenRejected)
  stopPeerWatch?.()
  stopPeerWatch = null
})
</script>

<template>
  <div class="relative min-h-screen w-full flex flex-col overflow-hidden bg-[var(--join-stage-bg)]">
    <div class="pointer-events-none absolute inset-0 bg-cover bg-center scale-[1.03]" :style="{ backgroundImage: `url('${previews.login}')` }" />
    <div class="pointer-events-none absolute inset-0" style="background: var(--join-scrim);" />

    <header class="df-on-media relative z-10 h-14 px-5 border-b border-white/10 bg-black/45 backdrop-blur-md flex items-center justify-between gap-3">
      <div class="flex items-center gap-3 min-w-0">
        <BrandLogo :size="28" />
        <span v-if="game?.world_name" class="text-xs text-slate-300 truncate hidden sm:inline">· {{ game.world_name }}</span>
      </div>
      <div class="flex items-center gap-2">
        <select v-model="locale" class="h-8 rounded-lg border border-white/15 bg-black/45 px-2.5 py-0 leading-8 text-xs text-slate-200 outline-none">
          <option v-for="opt in localeOptions" :key="opt.value" :value="opt.value" class="bg-[var(--join-select-bg)] text-slate-100">{{ opt.short }}</option>
        </select>
        <DfButton v-if="!isExternalShareGuest" size="xs" variant="outline" class="bg-black/45 text-slate-200 border-white/15" @click="router.push('/overview')">
          <ArrowLeft class="h-3.5 w-3.5" /><span>{{ t('backToOverview') }}</span>
        </DfButton>
      </div>
    </header>

    <div class="relative z-10 flex-1 flex items-center justify-center p-4 sm:p-8">
      <div class="w-full max-w-[1040px] grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_320px] gap-6 items-start">
        <div class="df-hero-frame df-liquid-glass rounded-3xl p-6 sm:p-7 space-y-5">
          <div class="space-y-1.5">
            <p v-if="showEyebrow" class="df-eyebrow">MULTIPLAYER TABLE</p>
            <h1 class="df-display text-2xl font-bold text-[var(--text-primary)]">{{ game?.world_name || t('joinTableTitle') }}</h1>
            <p class="text-xs text-[var(--text-muted)]">{{ game?.scene || t('joinTableSubtitle') }}</p>
          </div>

          <div v-if="peerRestoring" class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-5 text-xs text-[var(--accent-strong)]">
            {{ t(`peerState_${peerSession.state}`) }}…
          </div>

          <template v-else>
            <div v-if="!isExternalShareGuest" class="space-y-1">
              <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('gameKeyLabel') }}</label>
              <div class="flex gap-2">
                <DfInput v-model="gameKey" :placeholder="t('gameKeyLabel')" />
                <DfButton size="md" variant="outline" :loading="loading" @click="loadRoom">{{ t('refresh') }}</DfButton>
              </div>
            </div>

            <JoinReturningCard
              v-if="returningUserId && !needRoomPassword"
              :returning-seat="returningSeat"
              :rule-id="ruleId"
              @reenter="reenterTable"
            />

            <div v-if="needRoomPassword" class="rounded-2xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-5 space-y-3.5">
              <div class="flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]"><ShieldCheck class="h-4 w-4 text-[var(--accent-strong)]" /><span>{{ t('enterPassword') }}</span></div>
              <p class="text-xs text-[var(--text-muted)]">{{ t('joinRoomLockedHint') }}</p>
              <DfInput v-model="roomPassword" type="password" placeholder="••••••" @keydown.enter.prevent="unlockRoomPassword" />
              <p v-if="errMsg" class="text-xs text-[var(--danger)]">{{ errMsg }}</p>
              <DfButton variant="primary" size="md" class="w-full" :loading="joining" :disabled="!roomPassword" @click="unlockRoomPassword"><span>{{ t('confirm') }}</span><ArrowRight class="h-4 w-4" /></DfButton>
            </div>

            <div v-else class="space-y-4">
              <div v-if="allCards.length" class="space-y-1">
                <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('sharedCharacterLibrary') }}</label>
                <select :value="selectedCardId" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)]" @change="applySharedCard(($event.target as HTMLSelectElement).value)">
                  <option value="">{{ t('newCharacterCard') }}…</option>
                  <option v-for="c in allCards" :key="cardKeyOf(c)" :value="cardKeyOf(c)">
                    {{ c.source === 'local_vault' ? `[${t('localCardVaultTag')}] ` : '' }}{{ c.character_name }}{{ c.race || c.class ? ` · ${[c.race, c.class].filter(Boolean).join(' ')}` : '' }}
                  </option>
                </select>
              </div>

              <JoinBuilderLauncher
                v-if="ruleBuilder.supported && !selectedCardId"
                v-model:open="authBuilderOpen"
                :rule-id="ruleId" :ruleset-id="rulesetRuntimeId"
                :language="locale"
                :has-authoritative-builder="hasAuthoritativeBuilder"
                :has-built-char="Boolean(builtAuthoritativeChar)"
                :quick-presets="ruleBuilder.quickPresets"
                :selected-preset-id="selectedPresetId"
                :initial-name="draft.character_name"
                :initial-background="draft.background"
                :initial-portrait="draft.portrait"
                @toggle-preset="selectedPresetId = selectedPresetId === $event ? '' : $event"
                @submit="onAuthBuilderSubmit"
              />

              <CharacterSheetForm v-model="draft" mode="join" :rule-id="ruleId" :rule-attributes="ruleAttributes" :attribute-budget="attributeBudget" />

              <p v-if="errMsg" class="rounded-lg bg-[var(--danger-soft)] border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] px-3 py-2 text-xs text-[var(--danger)]">{{ errMsg }}</p>

              <DfButton variant="primary" size="lg" class="w-full" :loading="joining" :disabled="!canJoin" @click="joinTable">
                <span>{{ t('enterGame') }}</span><ArrowRight class="h-4 w-4" />
              </DfButton>

              <details class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/35 p-3 text-xs">
                <summary class="cursor-pointer font-medium text-[var(--text-muted)] hover:text-[var(--text-secondary)] select-none">
                  {{ t('localCardVaultTitle', { count: localVaultCards.length }) }}
                </summary>
                <div class="mt-3 space-y-3">
                  <div class="flex flex-wrap items-center gap-2">
                    <DfButton size="xs" variant="outline" @click="saveDraftToVault"><BookmarkPlus class="h-3.5 w-3.5" /><span>{{ t('saveDraftToLocalVault') }}</span></DfButton>
                  </div>
                  <LocalCardVaultPanel ref="vaultPanelRef" compact @vault-changed="refreshLocalVaultList" @passport-changed="gameKey.trim() && loadGameCards(gameKey.trim())" />
                </div>
              </details>
            </div>
          </template>
        </div>

        <JoinPartySidebar
          :party="party"
          :rule-id="ruleId"
          :rule-display-name="ruleDisplayName"
          :busy="joining"
          @claim-seat="handleClaimSeatFromSidebar"
        />
      </div>
    </div>

    <CreateCardReviewModal
      :open="reviewModalOpen"
      :character-name="draft.character_name"
      :source-rule-name="reviewSourceRule"
      :target-rule-name="ruleDisplayName"
      :presets="ruleBuilder.quickPresets"
      :initial-preset-id="selectedPresetId"
      :require-authoritative="hasAuthoritativeBuilder"
      @convert="onReviewConvert"
      @keep="onReviewKeep"
      @open-builder="reviewModalOpen = false; authBuilderOpen = true"
      @cancel="reviewModalOpen = false"
    />
  </div>
</template>
