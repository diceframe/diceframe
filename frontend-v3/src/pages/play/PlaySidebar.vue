<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  AlertTriangle,
  BookMarked,
  BookOpen,
  Brain,
  ChevronDown,
  Dices,
  Eye,
  FastForward,
  Image,
  ImagePlus,
  KeyRound,
  Layers,
  Map,
  Pin,
  Plus,
  RotateCcw,
  ScrollText,
  Settings2,
  Share2,
  Sparkles,
  SplitSquareHorizontal,
  Trash2,
  UserCircle2,
  Users,
  Wrench,
} from 'lucide-vue-next'
import DfImageLightbox from '@/components/common/DfImageLightbox.vue'
import SceneCard, { type RulesetGameplayScene } from '@/features/rulesets/SceneCard.vue'
import MapGraphPanel from './MapGraphPanel.vue'
import CharacterDossierCard from './CharacterDossierCard.vue'
import PartyMemberMenu from './PartyMemberMenu.vue'
import PlayTableTalkSection from './PlayTableTalkSection.vue'
import TableClocksAndClues from './TableClocksAndClues.vue'
import { gamesApi } from '@/api/endpoints'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import type { GameDetail, PlayerSeat, PrivateMessage, TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  game: GameDetail
  players: PlayerSeat[]
  npcs: Array<Record<string, unknown>>
  ruleAttrs?: Array<Record<string, unknown>>
  privateMessages: PrivateMessage[]
  scenes?: TacticalSceneProjection[]
  activeSceneId?: string
  sceneBackdropUrl?: string
  activeUserId?: string
  gameKey: string
  activeTab: 'character' | 'party' | 'scene' | 'gm'
  partySplitOpposite: boolean
  isGm?: boolean
  readonly?: boolean
  busy?: boolean
  tableTalkVersion?: number
  openScene?: RulesetGameplayScene | null
  combatActive?: boolean
  combatStateVersion?: number
  encounterPending?: boolean
}>(), {
  isGm: false,
  readonly: false,
  openScene: null,
  combatActive: false,
  combatStateVersion: 0,
  encounterPending: false,
})

const emit = defineEmits<{
  'open-board': []
  'select-scene': [sceneId: string]
  'select-user': [userId: string]
  'open-map-page': []
  traveled: []
  'open-edit-char': [player: PlayerSeat]
  'toggle-party-split': []
  'toggle-pause': []
  'advance-round': []
  'force-advance': []
  'rollback-round': []
  'open-recap': []
  'open-invite': []
  'open-workbench': []
  'open-preferences': []
  'open-room-password': []
  'open-lorebook-select': []
  'open-storyboard': []
  'open-manual-rolls': []
  'open-story-portraits': []
  'generate-scene-art': []
  'open-memory': []
  'open-lorebook': []
  'open-characters': []
  'jump-round': [round: number]
  'add-pin': [text: string, round: number]
  'delete-pin': [pinId: string]
  'copy-seat-link': [uid: string]
  'set-player-away': [uid: string, away: boolean]
  'set-player-control': [uid: string, mode: 'ai' | 'human']
  'kick-player': [uid: string]
  'scene-combat-started': []
  refresh: []
}>()

const { t } = useAppLocale()
const selectedSeatIndex = ref(0)
const activePlayer = computed<PlayerSeat | null>(() => {
  if (props.activeUserId) {
    const byId = props.players?.find(p => p.user_id === props.activeUserId)
    if (byId) return byId
  }
  return props.players?.[selectedSeatIndex.value] || props.players?.[0] || null
})
const openAccordion = ref<Record<string, boolean>>({
  skills: false,
  quests: true,
  perceptions: false,
  inventory: false,
  pins: false,
})
const galleryImages = ref<Array<{ asset_id: string; prompt?: string; round?: number; created_at?: string }>>([])
const quickPinText = ref('')
const sceneSubTab = ref<'locations' | 'tactical' | 'gallery'>('locations')
const lightboxSrc = ref('')
const lightboxAlt = ref('')
const galleryBlobUrls = ref<Record<string, string>>({})

function toggleAcc(key: string) {
  openAccordion.value[key] = !openAccordion.value[key]
}

function ratio(cur?: number, max?: number): number {
  const c = Number(cur ?? 0)
  const m = Number(max ?? 0)
  if (m <= 0) return 100
  return Math.max(0, Math.min(100, Math.round((c / m) * 100)))
}

function isAway(player: PlayerSeat): boolean {
  const rec = player as unknown as Record<string, unknown>
  return Boolean(rec.away || rec.is_away || (player.control as Record<string, unknown> | undefined)?.away)
}

const activeSkills = computed(() => {
  const raw = activePlayer.value?.character_sheet?.skills
  if (!Array.isArray(raw)) return []
  return raw.map(s => (typeof s === 'string' ? { name: s, value: undefined, effect: '' } : s))
})
const activeEquipment = computed(() => (Array.isArray(activePlayer.value?.character_sheet?.equipment) ? activePlayer.value!.character_sheet!.equipment! : []))
const activeInventory = computed(() => (Array.isArray(activePlayer.value?.character_sheet?.inventory) ? activePlayer.value!.character_sheet!.inventory! : []))
const activeKeyItems = computed(() => (Array.isArray(activePlayer.value?.character_sheet?.key_items) ? activePlayer.value!.character_sheet!.key_items! : []))
const totalItemCount = computed(() => activeEquipment.value.length + activeInventory.value.length + activeKeyItems.value.length)

const quests = computed(() => (Array.isArray(props.game.plot_tracker?.quests) ? props.game.plot_tracker!.quests! : []))
const relations = computed(() => (Array.isArray(props.game.plot_tracker?.relations) ? props.game.plot_tracker!.relations! : []))
const decisions = computed(() => (Array.isArray(props.game.plot_tracker?.decisions) ? props.game.plot_tracker!.decisions! : []))
const plotTrackerCount = computed(() => quests.value.length + relations.value.length)
const pins = computed(() => (Array.isArray(props.game.table_chronicle?.pins) ? props.game.table_chronicle!.pins : []))
const pinTokens = computed(() => Number(props.game.table_chronicle?.pin_tokens || 0))
const pinCap = computed(() => Number(props.game.table_chronicle?.pin_token_cap || 0))
const pinPercent = computed(() => (pinCap.value > 0 ? Math.min(100, Math.round((pinTokens.value / pinCap.value) * 100)) : 0))
const gmTitle = computed(() => props.game.gm_title || 'GM')

function submitQuickPin() {
  const txt = quickPinText.value.trim()
  if (!txt) return
  emit('add-pin', txt, Number(props.game.round_number || 1))
  quickPinText.value = ''
}

function openGalleryImage(img: { asset_id: string; prompt?: string }) {
  const url = galleryBlobUrls.value[img.asset_id]
  if (url) { lightboxSrc.value = url; lightboxAlt.value = img.prompt || img.asset_id }
}

async function loadGallery() {
  if (!props.gameKey) return
  try {
    const res = await gamesApi.generatedImages(props.gameKey)
    galleryImages.value = res.images || []
    for (const img of galleryImages.value) {
      if (!img.asset_id || galleryBlobUrls.value[img.asset_id]) continue
      void resolveAuthBlobUrl(`/generated-images/${encodeURIComponent(img.asset_id)}`)
        .then((url) => { galleryBlobUrls.value = { ...galleryBlobUrls.value, [img.asset_id]: url } })
        .catch(() => {})
    }
  } catch { /* ignore */ }
}

watch(
  () => [props.activeTab, props.gameKey],
  ([tab]) => { if (tab === 'scene') void loadGallery() },
  { immediate: true },
)
</script>

<template>
  <div class="h-full flex flex-col min-h-0 overflow-y-auto px-3.5 py-4 space-y-4">
    <!-- CHARACTER TAB -->
    <template v-if="activeTab === 'character'">
      <div v-if="activePlayer" class="space-y-4">
        <!-- Multi-seat selector -->
        <div v-if="players.length > 1" class="flex items-center gap-1 overflow-x-auto pb-0.5">
          <button
            v-for="(p, idx) in players"
            :key="p.user_id"
            type="button"
            class="shrink-0 h-7 px-2.5 rounded-lg border text-[11px] font-medium cursor-pointer"
            :class="activePlayer?.user_id === p.user_id
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
            @click="selectedSeatIndex = idx; emit('select-user', p.user_id)"
          >
            {{ p.character_name }}
          </button>
        </div>

        <!-- Flagship Character Dossier Card (P1-33) -->
        <CharacterDossierCard
          :player="activePlayer"
          :game="game"
          :rule-attrs="ruleAttrs"
          :scene-backdrop-url="sceneBackdropUrl"
          :seat-chip="activePlayer.user_id === activeUserId ? t('dossierYouChip') : undefined"
          @edit="emit('open-edit-char', $event)"
          @expand="emit('open-characters')"
        />

        <!-- Accordions: Skills / Quests & Plot / Perceptions / World Map / Items / Pinned Memories -->
        <div class="space-y-1.5">
          <section v-if="activeSkills.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden">
            <button type="button" class="w-full h-9 px-3 flex items-center justify-between text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer" @click="toggleAcc('skills')">
              <span class="inline-flex items-center gap-2"><Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('skills') }}</span>
              <span class="inline-flex items-center gap-1.5 text-[var(--text-muted)]">
                <span class="px-1.5 rounded-full bg-[var(--bg-surface-3)] text-[10.5px] tabular-nums">{{ activeSkills.length }}</span>
                <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.skills ? 'rotate-180' : ''" />
              </span>
            </button>
            <div v-if="openAccordion.skills" class="px-3 pb-2.5 pt-1.5 border-t border-[var(--border-subtle)] flex flex-wrap gap-1.5">
              <span v-for="(sk, i) in activeSkills" :key="i" :title="sk.effect || ''" class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
                {{ sk.name }}<strong v-if="sk.value !== undefined" class="ml-1 font-mono text-[var(--accent-strong)]">{{ sk.value }}</strong>
              </span>
            </div>
          </section>

          <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden">
            <button type="button" class="w-full h-9 px-3 flex items-center justify-between text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer" @click="toggleAcc('quests')">
              <span class="inline-flex items-center gap-2"><ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('quests') }}</span>
              <span class="inline-flex items-center gap-1.5 text-[var(--text-muted)]">
                <span class="px-1.5 rounded-full bg-[var(--bg-surface-3)] text-[10.5px] tabular-nums">{{ plotTrackerCount }}</span>
                <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.quests ? 'rotate-180' : ''" />
              </span>
            </button>
            <div v-if="openAccordion.quests" class="px-3 pb-2.5 pt-1.5 border-t border-[var(--border-subtle)] space-y-2">
              <p v-if="!quests.length && !relations.length && !decisions.length" class="text-[11.5px] text-[var(--text-muted)]">{{ t('none') }}</p>
              <div v-for="(q, i) in quests" :key="q.id || i" class="text-xs">
                <div class="font-medium text-[var(--text-primary)]">{{ q.title || q.name }}</div>
                <div v-if="q.progress || q.status" class="text-[11px] text-[var(--text-muted)]">{{ q.progress || q.status }}</div>
              </div>
              <div v-if="relations.length" class="pt-1.5 border-t border-[var(--border-subtle)]/60 space-y-1">
                <div v-for="(r, i) in relations" :key="i" class="text-[11.5px] flex items-center justify-between gap-2">
                  <span class="font-medium text-[var(--text-primary)] truncate">{{ r.name || r.npc }}</span>
                  <span class="text-[10.5px] text-[var(--accent-strong)] shrink-0">{{ r.attitude || r.status }}</span>
                </div>
              </div>
              <div v-if="decisions.length" class="pt-1.5 border-t border-[var(--border-subtle)]/60 space-y-1">
                <p v-for="(d, i) in decisions.slice(-5)" :key="i" class="text-[11px] text-[var(--text-secondary)]">
                  <span v-if="d.round" class="font-mono text-[var(--text-muted)] mr-1">R{{ d.round }}</span>{{ d.text || d.summary }}
                </p>
              </div>
            </div>
          </section>

          <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden">
            <button type="button" class="w-full h-9 px-3 flex items-center justify-between text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer" @click="toggleAcc('perceptions')">
              <span class="inline-flex items-center gap-2"><Eye class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('perceptions') }}</span>
              <span class="inline-flex items-center gap-1.5 text-[var(--text-muted)]">
                <span class="px-1.5 rounded-full bg-[var(--bg-surface-3)] text-[10.5px] tabular-nums">{{ privateMessages.length }}</span>
                <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.perceptions ? 'rotate-180' : ''" />
              </span>
            </button>
            <div v-if="openAccordion.perceptions" class="px-3 pb-2.5 pt-1.5 border-t border-[var(--border-subtle)] space-y-1.5">
              <p v-if="!privateMessages.length" class="text-[11.5px] text-[var(--text-muted)]">{{ t('none') }}</p>
              <div v-for="(item, i) in [...privateMessages].reverse().slice(0, 6)" :key="item.id || i" class="rounded-lg px-2.5 py-1.5 text-xs" :class="i === 0 ? 'bg-[var(--accent-soft)]/50 border border-[var(--accent-border)]/50 text-[var(--text-primary)]' : 'text-[var(--text-secondary)]'">
                <span v-if="item.round" class="font-mono text-[10.5px] text-[var(--text-muted)] mr-1">R{{ item.round }}</span>
                {{ item.text }}
              </div>
            </div>
          </section>

          <!-- P0-10 Fix: Scene Map opens World Map (NOT Tactical Board) -->
          <section class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/35 overflow-hidden">
            <button type="button" class="w-full px-3 py-2.5 flex items-center justify-between gap-2 text-left hover:brightness-110 cursor-pointer" @click="emit('open-map-page')">
              <div class="min-w-0">
                <span class="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--accent-strong)]">
                  <Map class="h-3.5 w-3.5 shrink-0" /><span>{{ t('sceneMap') }}</span>
                </span>
                <p v-if="game.scene" class="text-[11px] text-[var(--text-secondary)] truncate mt-0.5">{{ game.scene }}</p>
              </div>
              <span class="text-[11px] font-medium text-[var(--accent-strong)] shrink-0">{{ t('open') }} ↗</span>
            </button>
          </section>

          <section v-if="totalItemCount" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden">
            <button type="button" class="w-full h-9 px-3 flex items-center justify-between text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer" @click="toggleAcc('inventory')">
              <span class="inline-flex items-center gap-2"><BookMarked class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('inventory') }}</span>
              <span class="inline-flex items-center gap-1.5 text-[var(--text-muted)]">
                <span class="px-1.5 rounded-full bg-[var(--bg-surface-3)] text-[10.5px] tabular-nums">{{ totalItemCount }}</span>
                <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.inventory ? 'rotate-180' : ''" />
              </span>
            </button>
            <div v-if="openAccordion.inventory" class="px-3 pb-2.5 pt-2 border-t border-[var(--border-subtle)] space-y-2">
              <div v-if="activeEquipment.length" class="flex flex-wrap gap-1.5">
                <span v-for="(item, i) in activeEquipment" :key="`eq-${i}`" :title="item.effect || item.damage_dice || ''" class="px-2 py-0.5 rounded-md bg-[var(--accent-soft)] border border-[var(--accent-border)]/50 text-[11px] text-[var(--accent-strong)]">
                  {{ item.name }}<span v-if="item.damage_dice" class="ml-1 font-mono opacity-80">{{ item.damage_dice }}</span>
                </span>
              </div>
              <div v-if="activeInventory.length" class="flex flex-wrap gap-1.5">
                <span v-for="(item, i) in activeInventory" :key="`inv-${i}`" :title="item.effect || ''" class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
                  {{ item.name }}<span v-if="item.qty && item.qty > 1" class="ml-1 font-mono text-[var(--text-muted)]">×{{ item.qty }}</span>
                </span>
              </div>
              <div v-if="activeKeyItems.length" class="flex flex-wrap gap-1.5">
                <span v-for="(item, i) in activeKeyItems" :key="`ki-${i}`" :title="item.note || item.effect || ''" class="px-2 py-0.5 rounded-md bg-[var(--info-soft)] text-[11px] text-[var(--info)]">
                  {{ item.name }}
                </span>
              </div>
            </div>
          </section>

          <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden">
            <button type="button" class="w-full h-9 px-3 flex items-center justify-between text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer" @click="toggleAcc('pins')">
              <span class="inline-flex items-center gap-2"><Pin class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('pinnedMemories') }}</span>
              <span class="inline-flex items-center gap-1.5 text-[var(--text-muted)]">
                <span class="px-1.5 rounded-full bg-[var(--bg-surface-3)] text-[10.5px] tabular-nums">{{ pins.length }}</span>
                <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.pins ? 'rotate-180' : ''" />
              </span>
            </button>
            <div v-if="openAccordion.pins" class="px-3 pb-3 pt-2 border-t border-[var(--border-subtle)] space-y-2">
              <div v-if="pinCap > 0" class="space-y-1">
                <div class="flex items-center justify-between text-[10.5px] font-mono text-[var(--text-muted)]">
                  <span>{{ t('tokenUsage') }}</span>
                  <span>{{ pinTokens }} / {{ pinCap }} ({{ pinPercent }}%)</span>
                </div>
                <div class="h-1.5 rounded-full bg-[var(--bg-canvas)] overflow-hidden">
                  <div class="h-full rounded-full" :class="pinPercent >= 90 ? 'bg-[var(--danger)]' : pinPercent >= 70 ? 'bg-[var(--warning)]' : 'bg-[var(--accent)]'" :style="{ width: `${pinPercent}%` }" />
                </div>
              </div>
              <p v-if="!pins.length" class="text-[11.5px] text-[var(--text-muted)]">{{ t('none') }}</p>
              <div v-for="pin in pins" :key="pin.id" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 space-y-1 text-xs">
                <div class="flex items-center justify-between gap-2">
                  <button type="button" class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10.5px] font-mono text-[var(--accent-strong)] hover:brightness-115 cursor-pointer" @click="emit('jump-round', pin.round)">R{{ pin.round }}</button>
                  <button type="button" class="text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="emit('delete-pin', pin.id)"><Trash2 class="h-3 w-3" /></button>
                </div>
                <p class="text-[var(--text-secondary)] leading-relaxed">{{ pin.text }}</p>
              </div>
              <div class="flex gap-1.5 pt-1">
                <input v-model="quickPinText" type="text" :placeholder="t('pinToMemory')" class="h-7 flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)] outline-none" @keydown.enter.prevent="submitQuickPin">
                <button type="button" :disabled="!quickPinText.trim()" class="h-7 w-7 rounded-lg bg-[var(--accent)] text-[var(--accent-fg)] grid place-items-center disabled:opacity-40 cursor-pointer" @click="submitQuickPin"><Plus class="h-3.5 w-3.5" /></button>
              </div>
            </div>
          </section>
        </div>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)]">{{ t('noCharacters') }}</p>
    </template>

    <!-- PARTY TAB (Seats + PartyMemberMenu + Table Talk + Clocks & Clues) -->
    <template v-else-if="activeTab === 'party'">
      <div class="flex items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
        <span class="text-xs font-semibold text-[var(--text-secondary)] inline-flex items-center gap-1.5">
          <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          {{ t('party') }} ({{ players.length }})
        </span>
        <button type="button" class="hidden lg:inline-flex h-7 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] items-center gap-1 cursor-pointer" @click="emit('toggle-party-split')">
          <SplitSquareHorizontal class="h-3.5 w-3.5" />
          <span>{{ partySplitOpposite ? t('dockBack') : t('splitToOppositeSide') }}</span>
        </button>
      </div>

      <div class="space-y-2.5">
        <article v-for="p in players" :key="p.user_id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2">
          <div class="flex items-center justify-between gap-2">
            <div class="min-w-0">
              <strong class="block df-display text-[14px] font-bold text-[var(--text-primary)] truncate">{{ p.character_name }}</strong>
              <span class="text-[11px] text-[var(--text-muted)] truncate">
                {{ game.table_surface?.actor_summaries?.[p.user_id]?.subtitle || [p.character_sheet?.race, p.character_sheet?.class].filter(Boolean).join(' · ') }}
              </span>
            </div>
            <div class="flex items-center gap-1 shrink-0">
              <span v-if="isAway(p)" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--warning-soft)] text-[var(--warning)] font-semibold">{{ t('away') }}</span>
              <span v-if="p.control?.mode && p.control.mode !== 'human'" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--info-soft)] text-[var(--info)] font-mono uppercase">{{ p.control.mode }}</span>
              <span v-if="p.character_sheet?.level" class="text-[10.5px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">Lv.{{ p.character_sheet.level }}</span>
              <PartyMemberMenu
                :player="p"
                :is-gm="isGm"
                :current-user-id="activeUserId"
                :gm-uid="game.gm_uid"
                :member-count="players.length"
                :away="isAway(p)"
                :busy="busy"
                @copy-link="emit('copy-seat-link', $event)"
                @edit="emit('open-edit-char', $event)"
                @set-away="(uid, val) => emit('set-player-away', uid, val)"
                @set-control="(uid, mode) => emit('set-player-control', uid, mode)"
                @kick="emit('kick-player', $event)"
              />
            </div>
          </div>
          <div v-if="p.character_sheet?.max_hp" class="flex items-center gap-2 text-[11px]">
            <div class="flex-1 h-1.5 rounded-full bg-[var(--bg-canvas)]/80 overflow-hidden">
              <div class="h-full rounded-full bg-[var(--success)]" :style="{ width: `${ratio(p.character_sheet.hp, p.character_sheet.max_hp)}%` }" />
            </div>
            <span class="font-mono text-[var(--text-muted)] tabular-nums">{{ p.character_sheet.hp }}/{{ p.character_sheet.max_hp }}</span>
          </div>
        </article>
      </div>

      <!-- Table Talk & Private Notes (migrated cleanly from retired PlayTableHubModal) -->
      <PlayTableTalkSection
        :game-key="gameKey"
        :players="players"
        :private-messages="privateMessages"
        :gm-title="gmTitle"
        :is-gm="isGm"
        :readonly="readonly"
        :refresh-version="tableTalkVersion"
        @refresh="emit('refresh')"
      />

      <!-- Progress Clocks & Clue Board (P2-08) -->
      <TableClocksAndClues :game-key="gameKey" :readonly="readonly" />

      <!-- NPC Bonds -->
      <div v-if="game.bonds?.length" class="space-y-2 pt-3 border-t border-[var(--border-subtle)]">
        <h4 class="text-xs font-semibold text-[var(--text-secondary)]">NPC ({{ game.bonds.length }})</h4>
        <div v-for="(b, i) in game.bonds" :key="i" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2 text-xs flex items-center justify-between gap-2">
          <span class="font-medium text-[var(--text-primary)] truncate">{{ b.name }}</span>
          <span class="px-2 py-0.5 rounded bg-[var(--accent-soft)] text-[10.5px] text-[var(--accent-strong)] shrink-0">{{ b.tier }}</span>
        </div>
      </div>
    </template>

    <!-- SCENE TAB -->
    <template v-else-if="activeTab === 'scene'">
      <div class="space-y-3.5">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-1.5">
          <h3 class="text-[10.5px] font-bold uppercase tracking-wider text-[var(--accent-strong)]">{{ t('currentScene') }}</h3>
          <p class="text-[13px] text-[var(--text-primary)] leading-relaxed">{{ game.scene || game.world_name }}</p>
        </div>

        <SceneCard
          v-if="openScene && !combatActive"
          :game-key="gameKey"
          :scene="openScene"
          :is-gm="isGm"
          :players="players"
          :run-id="game.run_id || ''"
          :state-version="combatStateVersion"
          :encounter-pending="encounterPending"
          @started="emit('scene-combat-started')"
          @requested="emit('refresh')"
          @resumed="emit('refresh')"
          @revoked="emit('refresh')"
          @replaced="emit('refresh')"
        />

        <div class="grid grid-cols-3 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-[11px]">
          <button type="button" class="h-7 rounded-lg font-medium transition-colors cursor-pointer" :class="sceneSubTab === 'locations' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'" @click="sceneSubTab = 'locations'">{{ t('sceneTabLocations') }}</button>
          <button type="button" class="h-7 rounded-lg font-medium transition-colors cursor-pointer" :class="sceneSubTab === 'tactical' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'" @click="sceneSubTab = 'tactical'">{{ t('sceneTabTactical') }}</button>
          <button type="button" class="h-7 rounded-lg font-medium transition-colors cursor-pointer" :class="sceneSubTab === 'gallery' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'" @click="sceneSubTab = 'gallery'">{{ t('sceneTabGallery') }} ({{ galleryImages.length }})</button>
        </div>

        <template v-if="sceneSubTab === 'locations'">
          <MapGraphPanel :game-key="gameKey" :current-scene="game.scene" compact @traveled="emit('traveled')" />
          <button type="button" class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs text-[var(--text-secondary)] hover:text-[var(--accent-strong)] hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-map-page')">
            {{ t('open') }} ↗
          </button>
        </template>

        <template v-else-if="sceneSubTab === 'tactical'">
          <button type="button" class="w-full h-9 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center justify-center gap-1.5 cursor-pointer hover:brightness-110" @click="emit('open-board')">
            <Map class="h-4 w-4" />
            <span>{{ t('openTacticalBoard') }}</span>
          </button>
          <div v-if="scenes?.length" class="space-y-2">
            <article v-for="sc in scenes" :key="sc.canonical_id" class="rounded-xl border p-3 flex items-center justify-between gap-2" :class="activeSceneId === sc.canonical_id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/50' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70'">
              <div class="min-w-0">
                <strong class="block text-xs text-[var(--text-primary)] truncate">{{ sc.display_name || sc.canonical_id }}</strong>
                <span class="text-[10.5px] font-mono text-[var(--text-muted)]">{{ Object.keys(sc.placeables?.tokens || {}).length }}</span>
              </div>
              <button type="button" class="h-7 px-2.5 rounded-lg border border-[var(--accent-border)] bg-[var(--bg-surface-1)] text-[11px] font-medium text-[var(--accent-strong)] cursor-pointer shrink-0" @click="emit('select-scene', sc.canonical_id)">{{ t('open') }}</button>
            </article>
          </div>
          <p v-else class="text-xs text-[var(--text-muted)] text-center py-4">{{ t('noTacticalSceneYet') }}</p>
        </template>

        <template v-else>
          <div v-if="isGm" class="grid grid-cols-1 gap-2">
            <button type="button" :disabled="busy" class="w-full h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] inline-flex items-center justify-center gap-1.5 hover:border-[var(--accent-border)] cursor-pointer disabled:opacity-50" @click="emit('generate-scene-art')">
              <ImagePlus class="h-4 w-4 text-[var(--accent-strong)]" />
              <span>{{ t('generateSceneArt') }}</span>
            </button>
            <button type="button" :disabled="busy" class="w-full h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] inline-flex items-center justify-center gap-1.5 hover:border-[var(--accent-border)] cursor-pointer disabled:opacity-50" @click="emit('open-storyboard')">
              <Image class="h-4 w-4 text-[var(--accent-strong)]" />
              <span>{{ t('generateRoundIllustration') }}</span>
            </button>
          </div>
          <div v-if="galleryImages.length" class="grid grid-cols-2 gap-2 pt-1">
            <button v-for="img in galleryImages" :key="img.asset_id" type="button" class="group relative aspect-video rounded-xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-border)] bg-[var(--bg-surface-2)] cursor-pointer" @click="openGalleryImage(img)">
              <img v-if="galleryBlobUrls[img.asset_id]" :src="galleryBlobUrls[img.asset_id]" :alt="img.prompt || img.asset_id" class="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105">
              <span v-if="img.round" class="absolute bottom-1 right-1 px-1.5 py-0.5 rounded bg-[var(--bg-canvas)]/80 text-[10px] font-mono text-[var(--text-primary)]">#{{ img.round }}</span>
            </button>
          </div>
          <p v-else class="text-xs text-[var(--text-muted)] text-center py-4">{{ t('none') }}</p>
        </template>

        <div v-if="npcs.length" class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
          <h4 class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('loreTypeNpc') }} ({{ npcs.length }})</h4>
          <div v-for="(npc, i) in npcs" :key="String(npc.id || i)" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3">
            <div class="text-xs font-bold text-[var(--text-primary)]">{{ npc.character_name || npc.name }}</div>
            <div v-if="npc.description || npc.role" class="text-[11px] text-[var(--text-muted)] mt-0.5 line-clamp-2">{{ npc.description || npc.role }}</div>
          </div>
        </div>
      </div>

      <DfImageLightbox :src="lightboxSrc" :alt="lightboxAlt" @close="lightboxSrc = ''" />
    </template>

    <!-- GM WORKBENCH TAB (P0-10 + P0-11 + P0-12 + P1-10) -->
    <template v-else-if="isGm">
      <div class="space-y-2">
        <div class="flex items-center gap-1.5 text-xs font-semibold text-[var(--accent-strong)] pb-2 border-b border-[var(--border-subtle)]">
          <Wrench class="h-3.5 w-3.5" />
          <span>{{ t('gmWorkbench') }}</span>
        </div>

        <button v-if="game.state === 'active_judgment'" type="button" :disabled="busy" class="w-full h-9 px-3 rounded-xl border border-[var(--warning)]/60 bg-[var(--warning-soft)] text-xs font-semibold text-[var(--warning)] flex items-center gap-2 hover:brightness-110 cursor-pointer" @click="emit('force-advance')">
          <AlertTriangle class="h-3.5 w-3.5" />
          <span>{{ t('forceAdvance') }}</span>
        </button>

        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] flex items-center gap-2 hover:brightness-110 cursor-pointer" @click="emit('open-workbench')">
          <Layers class="h-3.5 w-3.5" />
          <span>{{ t('playDeepWorkbench') }}</span>
        </button>
        <button type="button" :disabled="busy" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('toggle-pause')">
          <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ game.state === 'paused' ? t('resume') : t('pause') }}</span>
        </button>
        <button type="button" :disabled="busy" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('advance-round')">
          <FastForward class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('advanceRound') }}</span>
        </button>
        <button type="button" :disabled="busy" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('rollback-round')">
          <RotateCcw class="h-3.5 w-3.5 text-[var(--warning)]" />
          <span>{{ t('rollbackRound') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-manual-rolls')">
          <Dices class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('manualRollsTitle') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-recap')">
          <ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('storyRecap') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-storyboard')">
          <Image class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('generateRoundIllustration') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-story-portraits')">
          <UserCircle2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('storyPortraits') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-lorebook-select')">
          <BookOpen class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('lorebookSelectTitle') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-invite')">
          <Share2 class="h-3.5 w-3.5 text-[var(--info)]" />
          <span>{{ t('multiplayerInvite') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-room-password')">
          <KeyRound class="h-3.5 w-3.5 text-[var(--info)]" />
          <span>{{ t('roomPassword') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-preferences')">
          <Settings2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('tabSessionPrefs') }}</span>
        </button>

        <div class="my-2 df-ornate-divider" />

        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-memory')">
          <Brain class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('memoryVault') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-lorebook')">
          <BookMarked class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('lorebook') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-characters')">
          <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('navCharacters') }}</span>
        </button>
      </div>
    </template>
  </div>
</template>
