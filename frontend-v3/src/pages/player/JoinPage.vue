<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, KeyRound, ShieldCheck, Sparkles, Users } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import CharacterSheetForm, { type CharacterFormDraft, type RuleAttrSpec } from '@/components/character/CharacterSheetForm.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { charactersApi, gamesApi } from '@/api/endpoints'
import { discoverRuleBuilder, finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { errorMessage, getRoomToken, getSeatToken, setCurrentGameKey, storeRoomToken, storeSeatToken } from '@/api/client'
import type { CharacterCard, GameDetail, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useThemeState } from '@/lib/theme'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { locale, t, options: localeOptions } = useAppLocale()
const showEyebrow = computed(() => locale.value === 'zh-CN' || locale.value === 'ja')
const { previews } = useThemeState()
const toast = useToastStore()

const gameKey = ref(String(route.query.game || ''))
const seatToken = ref(String(route.query.seat || route.query.token || ''))
const showManualSeatInput = ref(false)
const roomPassword = ref('')
const needRoomPassword = ref(false)
const returningUserId = ref('')
const game = ref<GameDetail | null>(null)
const party = ref<PlayerSeat[]>([])
const sharedCards = ref<CharacterCard[]>([])
const ruleAttributes = ref<RuleAttrSpec[]>([])
const attributeBudget = ref(0)
const ruleBuilder = ref<RuleBuilderDiscovery>({ supported: false, quickPresets: [], genericChoices: null })
const selectedPresetId = ref('')
const selectedCardId = ref('')

const draft = ref<CharacterFormDraft>({
  character_name: '',
  race: '',
  class: '',
  level: 1,
  hp: '',
  max_hp: '',
  background: '',
  portrait: null,
  attributes: {},
  skills: [{ name: '', value: '' }],
})

const loading = ref(false)
const joining = ref(false)
const errMsg = ref('')

const ruleId = computed(() => String(game.value?.rule_id || ''))
const canJoin = computed(() =>
  Boolean(gameKey.value.trim()) && (Boolean(seatToken.value.trim()) || Boolean(draft.value.character_name.trim())),
)

function normalizeRuleAttributes(raw: unknown): RuleAttrSpec[] {
  if (Array.isArray(raw)) {
    return raw
      .map(item => {
        if (!item || typeof item !== 'object') return null
        const r = item as Record<string, unknown>
        const key = String(r.key || r.id || '').trim()
        return key ? { key, name: String(r.name || r.label || ''), min: Number(r.min ?? 1), max: Number(r.max ?? 20) } : null
      })
      .filter((x): x is NonNullable<typeof x> => x !== null)
  }
  if (raw && typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>).map(([k, v]) => {
      const r = (v && typeof v === 'object' ? v : {}) as Record<string, unknown>
      return { key: k, name: String(r.name || r.label || ''), min: Number(r.min ?? 1), max: Number(r.max ?? 20) }
    })
  }
  return []
}

function seedDefaultAttributes(specs: RuleAttrSpec[]) {
  const next: Record<string, number> = { ...draft.value.attributes }
  for (const attr of specs) {
    if (next[attr.key] === undefined) {
      const min = Number(attr.min ?? 1)
      const max = Number(attr.max ?? 20)
      next[attr.key] = Math.round((min + max) / 2)
    }
  }
  draft.value.attributes = next
}

async function loadRoom() {
  const key = gameKey.value.trim()
  if (!key) return
  loading.value = true
  errMsg.value = ''
  try {
    const detail = await gamesApi.detail(key)
    game.value = detail
    const hasPw = Boolean((detail as unknown as Record<string, unknown>).has_room_password)
    if (hasPw && !getRoomToken(key)) {
      needRoomPassword.value = true
      party.value = []
      return
    }
    needRoomPassword.value = false

    const [charsRes, cardsRes] = await Promise.allSettled([
      gamesApi.characters(key),
      charactersApi.listCards(),
    ])
    if (charsRes.status === 'fulfilled') {
      const rec = charsRes.value as unknown as Record<string, unknown>
      party.value = charsRes.value.players || []
      const meta = (rec.rule_meta && typeof rec.rule_meta === 'object' ? rec.rule_meta : {}) as Record<string, unknown>
      ruleAttributes.value = normalizeRuleAttributes(rec.attributes || meta.attributes)
      attributeBudget.value = Number(rec.attribute_total || meta.attribute_points || 0)
      seedDefaultAttributes(ruleAttributes.value)
    }
    if (cardsRes.status === 'fulfilled') sharedCards.value = cardsRes.value.cards || []

    // Check if returning seat member is already in party
    const storedUid = localStorage.getItem(`trpg_play_user_${key}`) || ''
    returningUserId.value = storedUid && party.value.some(p => p.user_id === storedUid) ? storedUid : ''

    if (detail.rule_id) {
      ruleBuilder.value = await discoverRuleBuilder(detail.rule_id, locale.value)
      if (!selectedPresetId.value && ruleBuilder.value.quickPresets.length) {
        selectedPresetId.value = ruleBuilder.value.quickPresets[0].id
      }
    }
  } catch (err) {
    errMsg.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function unlockRoomPassword() {
  const key = gameKey.value.trim()
  if (!key || !roomPassword.value.trim()) return
  joining.value = true
  errMsg.value = ''
  try {
    const pw = await gamesApi.verifyRoomPassword(key, roomPassword.value.trim())
    if (pw.room_token) storeRoomToken(key, pw.room_token)
    roomPassword.value = ''
    needRoomPassword.value = false
    await loadRoom()
    if (seatToken.value.trim() && !needRoomPassword.value) await joinTable()
  } catch (err) {
    errMsg.value = errorMessage(err)
  } finally {
    joining.value = false
  }
}

function applySharedCard(cardId: string) {
  selectedCardId.value = cardId
  const card = sharedCards.value.find(c => String(c.card_id || c.id) === cardId)
  if (!card) return
  draft.value.character_name = card.character_name || draft.value.character_name
  draft.value.race = card.race || ''
  draft.value.class = card.class || ''
  draft.value.background = card.background || ''
  draft.value.portrait = card.portrait || null
  if (card.attributes) draft.value.attributes = { ...draft.value.attributes, ...card.attributes }
  if (Array.isArray(card.skills) && card.skills.length) {
    draft.value.skills = card.skills.map(s =>
      typeof s === 'string'
        ? { name: s, value: '' }
        : { name: s.name || '', value: s.value ?? '', effect: s.effect || '' },
    )
  }
}

function reenterTable() {
  const key = gameKey.value.trim()
  if (!key || !returningUserId.value) return
  setCurrentGameKey(key)
  void router.push({ name: 'play', query: { game: key, user: returningUserId.value, share: '1' } })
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
        const res = await gamesApi.claimSeatToken(key, effectiveSeat)
        userId = String(res.user_id || '')
        if (res.seat_token) storeSeatToken(key, res.seat_token)
      } catch (claimErr) {
        seatToken.value = ''
        storeSeatToken(key, '')
        showManualSeatInput.value = true
        throw claimErr
      }
    } else {
      const matchedCard = selectedCardId.value
        ? sharedCards.value.find(c => String(c.card_id || c.id) === selectedCardId.value)
        : null
      const cardHasAuth = Boolean((matchedCard as unknown as Record<string, unknown> | null)?.ruleset_character)
      let payload: Record<string, unknown> = {
        character_name: draft.value.character_name.trim(),
        race: draft.value.race.trim() || undefined,
        class: draft.value.class.trim() || undefined,
        hp: draft.value.hp === '' ? undefined : Number(draft.value.hp),
        background: draft.value.background.trim() || undefined,
        portrait: draft.value.portrait || undefined,
        attributes: Object.keys(draft.value.attributes).length ? draft.value.attributes : undefined,
        skills: draft.value.skills
          .filter(s => s.name.trim())
          .map(s => ({ name: s.name.trim(), value: s.value === '' ? 0 : Number(s.value), ...(s.effect?.trim() ? { effect: s.effect.trim() } : {}) })),
        character_card_id: selectedCardId.value || undefined,
        join_as_new: true,
      }
      if (ruleBuilder.value.supported && !cardHasAuth && ruleId.value) {
        const finalized = await finalizeAuthoritativeCharacter(ruleId.value, ruleBuilder.value, {
          presetId: selectedPresetId.value || ruleBuilder.value.quickPresets[0]?.id,
          name: draft.value.character_name.trim(),
          background: draft.value.background.trim(),
          language: locale.value,
        })
        if (finalized) {
          payload = { ...finalized, character_name: draft.value.character_name.trim(), portrait: draft.value.portrait || undefined, join_as_new: true }
        }
      }
      const res = await gamesApi.joinAsPlayer(key, payload)
      userId = String(res.user_id || '')
      if (res.seat_token) storeSeatToken(key, res.seat_token)
    }
    if (userId) {
      try { localStorage.setItem(`trpg_play_user_${key}`, userId) } catch { /* ignore */ }
    }
    setCurrentGameKey(key)
    toast.success(t('enterGame'))
    void router.push({ name: 'play', query: { game: key, ...(userId ? { user: userId } : {}), share: '1' } })
  } catch (err) {
    errMsg.value = errorMessage(err)
  } finally {
    joining.value = false
  }
}

function controlLabel(mode?: string): string {
  if (mode === 'ai') return t('seatControlAi')
  if (mode === 'unclaimed') return t('seatControlUnclaimed')
  return t('seatControlHuman')
}

onMounted(async () => {
  const key = gameKey.value.trim()
  const rawSeat = String(route.query.seat || route.query.token || '')
  if (key && rawSeat) {
    storeSeatToken(key, rawSeat)
    seatToken.value = rawSeat
    void router.replace({ name: 'join', query: { game: key } })
  }
  if (key) {
    await loadRoom()
    if (rawSeat && !needRoomPassword.value) await joinTable()
  }
})
</script>

<template>
  <div class="relative min-h-screen w-full flex flex-col overflow-hidden bg-[#080b13]">
    <div class="pointer-events-none absolute inset-0 bg-cover bg-center scale-[1.03]" :style="{ backgroundImage: `url('${previews.login}')` }" />
    <div class="pointer-events-none absolute inset-0" style="background: linear-gradient(180deg, rgba(8,11,19,0.58) 0%, rgba(8,11,19,0.92) 100%);" />

    <!-- Top Join HUD Bar -->
    <header class="df-on-media relative z-10 h-14 px-5 border-b border-white/10 bg-black/45 backdrop-blur-md flex items-center justify-between gap-3">
      <div class="flex items-center gap-3 min-w-0">
        <BrandLogo :size="28" />
        <span v-if="game?.world_name" class="text-xs text-slate-300 truncate hidden sm:inline">· {{ game.world_name }}</span>
      </div>
      <div class="flex items-center gap-2">
        <select v-model="locale" class="h-8 rounded-lg border border-white/15 bg-black/45 px-2.5 py-0 leading-8 text-xs text-slate-200 outline-none">
          <option v-for="opt in localeOptions" :key="opt.value" :value="opt.value" class="bg-[#0e131f] text-slate-100">{{ opt.short }}</option>
        </select>
        <DfButton size="xs" variant="outline" class="bg-black/45 text-slate-200 border-white/15" @click="router.push('/overview')">
          <ArrowLeft class="h-3.5 w-3.5" /><span>{{ t('backToOverview') }}</span>
        </DfButton>
      </div>
    </header>

    <div class="relative z-10 flex-1 flex items-center justify-center p-4 sm:p-8">
      <div class="w-full max-w-[1040px] grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_320px] gap-6 items-start">
        <!-- Main Join Panel -->
        <div class="df-hero-frame df-liquid-glass rounded-3xl p-6 sm:p-7 space-y-5">
          <div class="space-y-1.5">
            <p v-if="showEyebrow" class="df-eyebrow">MULTIPLAYER TABLE</p>
            <h1 class="df-display text-2xl font-bold text-[var(--text-primary)]">{{ game?.world_name || t('joinTableTitle') }}</h1>
            <p class="text-xs text-[var(--text-muted)]">{{ game?.scene || t('joinTableSubtitle') }}</p>
          </div>

          <!-- Room Key Input (Hidden when already loaded from invite link unless user edits) -->
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('gameKeyLabel') }}</label>
            <div class="flex gap-2">
              <DfInput v-model="gameKey" :placeholder="t('gameKeyLabel')" />
              <DfButton size="md" variant="outline" :loading="loading" @click="loadRoom">{{ t('refresh') }}</DfButton>
            </div>
          </div>

          <!-- Returning Member Quick Re-enter Banner -->
          <div v-if="returningUserId && !needRoomPassword" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span class="font-medium text-[var(--accent-strong)]">{{ t('joinReturningBanner') }}</span>
            <DfButton size="xs" variant="primary" @click="reenterTable">
              <span>{{ t('joinReenterNow') }}</span><ArrowRight class="h-3.5 w-3.5" />
            </DfButton>
          </div>

          <!-- Stage 1: Room Password Gate -->
          <div v-if="needRoomPassword" class="rounded-2xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-5 space-y-3.5">
            <div class="flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]">
              <ShieldCheck class="h-4 w-4 text-[var(--accent-strong)]" /><span>{{ t('enterPassword') }}</span>
            </div>
            <p class="text-xs text-[var(--text-muted)]">{{ t('joinRoomLockedHint') }}</p>
            <DfInput v-model="roomPassword" type="password" placeholder="••••••" @keydown.enter.prevent="unlockRoomPassword" />
            <p v-if="errMsg" class="text-xs text-[var(--danger)]">{{ errMsg }}</p>
            <DfButton variant="primary" size="md" class="w-full" :loading="joining" :disabled="!roomPassword.trim()" @click="unlockRoomPassword">
              <span>{{ t('confirm') }}</span><ArrowRight class="h-4 w-4" />
            </DfButton>
          </div>

          <!-- Stage 2: Character Setup (Reuses Shared CharacterSheetForm) -->
          <div v-else class="space-y-4">
            <!-- Shared Library Picker -->
            <div v-if="sharedCards.length" class="space-y-1">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('sharedCharacterLibrary') }}</label>
              <select
                :value="selectedCardId"
                class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)]"
                @change="applySharedCard(($event.target as HTMLSelectElement).value)"
              >
                <option value="">{{ t('newCharacterCard') }}…</option>
                <option v-for="c in sharedCards" :key="String(c.card_id || c.id)" :value="String(c.card_id || c.id)">
                  {{ c.character_name }}{{ c.race || c.class ? ` · ${[c.race, c.class].filter(Boolean).join(' ')}` : '' }}
                </option>
              </select>
            </div>

            <!-- Authoritative Ruleset Quick Presets -->
            <div v-if="ruleBuilder.supported && ruleBuilder.quickPresets.length" class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/30 p-3.5 space-y-2">
              <span class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
                <Sparkles class="h-3.5 w-3.5" />{{ t('joinQuickBuildMode') }}
              </span>
              <div class="flex flex-wrap gap-1.5">
                <button
                  v-for="preset in ruleBuilder.quickPresets"
                  :key="preset.id"
                  type="button"
                  class="h-7 px-2.5 rounded-lg border text-xs cursor-pointer transition-colors"
                  :class="selectedPresetId === preset.id
                    ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
                  @click="selectedPresetId = preset.id"
                >
                  {{ preset.name }}
                </button>
              </div>
            </div>

            <CharacterSheetForm
              v-model="draft"
              mode="join"
              :rule-id="ruleId"
              :rule-attributes="ruleAttributes"
              :attribute-budget="attributeBudget"
            />

            <!-- Optional Manual Seat Recovery Token Toggle -->
            <div class="pt-1 space-y-2">
              <button
                type="button"
                class="text-xs text-[var(--text-muted)] hover:text-[var(--accent-strong)] inline-flex items-center gap-1 cursor-pointer"
                @click="showManualSeatInput = !showManualSeatInput"
              >
                <KeyRound class="h-3.5 w-3.5" /><span>{{ t('joinManualSeatToken') }}</span>
              </button>
              <DfInput v-if="showManualSeatInput" v-model="seatToken" :placeholder="t('seatTokenLabel')" />
            </div>

            <p v-if="errMsg" class="rounded-lg bg-[var(--danger-soft)] border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] px-3 py-2 text-xs text-[var(--danger)]">
              {{ errMsg }}
            </p>

            <DfButton variant="primary" size="lg" class="w-full" :loading="joining" :disabled="!canJoin" @click="joinTable">
              <span>{{ t('enterGame') }}</span><ArrowRight class="h-4 w-4" />
            </DfButton>
          </div>
        </div>

        <!-- Right Party Roster Preview Sidebar (With Real Avatars) -->
        <aside class="df-liquid-glass rounded-3xl p-5 space-y-3.5">
          <div class="flex items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
            <span class="text-xs font-bold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
              <Users class="h-4 w-4" />{{ t('partyPreviewTitle') }}
            </span>
            <span class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[11px] font-mono text-[var(--accent-strong)]">{{ party.length }}</span>
          </div>
          <p v-if="game?.rule_name || game?.rule_id" class="text-[11px] font-mono text-[var(--text-muted)]">{{ game.rule_name || game.rule_id }}</p>
          <p v-if="!party.length" class="py-6 text-center text-xs text-[var(--text-muted)]">{{ t('noCharacters') }}</p>
          <div v-else class="space-y-2.5 max-h-[480px] overflow-y-auto">
            <article v-for="p in party" :key="p.user_id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/80 p-3 flex items-center gap-3">
              <PortraitImage :portrait="p.character_sheet?.portrait" :rule-id="ruleId" :seed="p.user_id" :name="p.character_name" :size="38" />
              <div class="min-w-0 flex-1 space-y-0.5">
                <div class="flex items-center justify-between gap-1.5">
                  <strong class="text-xs font-bold text-[var(--text-primary)] truncate">{{ p.character_name }}</strong>
                  <span class="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold shrink-0">Lv.{{ p.character_sheet?.level || 1 }}</span>
                </div>
                <p class="text-[11px] text-[var(--text-muted)] truncate">
                  {{ [p.character_sheet?.race, p.character_sheet?.class].filter(Boolean).join(' · ') }}
                  <span v-if="p.control?.mode"> · {{ controlLabel(p.control.mode) }}</span>
                </p>
                <p v-if="p.character_sheet?.max_hp" class="text-[11px] font-mono text-[var(--text-secondary)]">
                  HP {{ p.character_sheet.hp }} / {{ p.character_sheet.max_hp }}
                </p>
              </div>
            </article>
          </div>
        </aside>
      </div>
    </div>
  </div>
</template>
