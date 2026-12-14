<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { BookMarked, Brain, ChevronDown, Coins, Eye, FastForward, Heart, Image, ImagePlus, Map, Pin, Plus, RotateCcw, ScrollText, Share2, Shield, Sparkles, SplitSquareHorizontal, Trash2, Users, Wrench } from 'lucide-vue-next'
import DfImageLightbox from '@/components/common/DfImageLightbox.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import MapGraphPanel from './MapGraphPanel.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import type { GameDetail, PlayerSeat, PrivateMessage, TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  game: GameDetail
  players: PlayerSeat[]
  npcs: Array<Record<string, unknown>>
  privateMessages: PrivateMessage[]
  scenes?: TacticalSceneProjection[]
  activeSceneId?: string
  sceneBackdropUrl?: string
  activeUserId?: string
  gameKey: string
  activeTab: 'character' | 'party' | 'scene' | 'gm'
  partySplitOpposite: boolean
  busy?: boolean
}>()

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
  'rollback-round': []
  'open-recap': []
  'open-invite': []
  'generate-scene-art': []
  'open-memory': []
  'open-lorebook': []
  'open-characters': []
  'jump-round': [round: number]
  'add-pin': [text: string, round: number]
  'delete-pin': [pinId: string]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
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
const illustrating = ref(false)
const quickPinText = ref('')
const sceneSubTab = ref<'locations' | 'tactical' | 'gallery'>('locations')
const lightboxSrc = ref('')
const lightboxAlt = ref('')

function toggleAcc(key: string) {
  openAccordion.value[key] = !openAccordion.value[key]
}

function ratio(cur?: number, max?: number): number {
  const c = Number(cur ?? 0)
  const m = Number(max ?? 0)
  if (m <= 0) return 100
  return Math.max(0, Math.min(100, Math.round((c / m) * 100)))
}

const activeSheet = computed<Record<string, unknown>>(() => (activePlayer.value?.character_sheet || {}) as Record<string, unknown>)
const activeSkills = computed(() => {
  const raw = activePlayer.value?.character_sheet?.skills
  if (!Array.isArray(raw)) return []
  return raw.map(s => (typeof s === 'string' ? { name: s, value: undefined, effect: '' } : s))
})
const activeEquipment = computed(() => (Array.isArray(activePlayer.value?.character_sheet?.equipment) ? activePlayer.value!.character_sheet!.equipment! : []))
const activeInventory = computed(() => (Array.isArray(activePlayer.value?.character_sheet?.inventory) ? activePlayer.value!.character_sheet!.inventory! : []))
const activeKeyItems = computed(() => (Array.isArray(activePlayer.value?.character_sheet?.key_items) ? activePlayer.value!.character_sheet!.key_items! : []))
const totalItemCount = computed(() => activeEquipment.value.length + activeInventory.value.length + activeKeyItems.value.length)
const activeConditions = computed<string[]>(() =>
  Array.isArray(activeSheet.value.conditions) ? activeSheet.value.conditions.map(c => String(c)) : [],
)
const dynamicResources = computed(() => {
  const res = activePlayer.value?.character_sheet?.resources || {}
  const hasPrimaryHp = Boolean(activePlayer.value?.character_sheet?.max_hp)
  return Object.entries(res).filter(([k, v]) => {
    if (!v || (v.max === undefined && v.current === undefined)) return false
    if (hasPrimaryHp && k.toLowerCase() === 'hp') return false
    return true
  })
})
const currencyAmount = computed(() => {
  const sheet = activePlayer.value?.character_sheet
  return sheet?.currency?.amount ?? sheet?.gold
})
const currencyUnit = computed(() => {
  const sheet = activePlayer.value?.character_sheet as Record<string, unknown> | undefined
  const curr = sheet?.currency as Record<string, unknown> | undefined
  const fromRule = (props.game as Record<string, unknown>)?.rule_meta as Record<string, unknown> | undefined
  return String(curr?.unit || curr?.name || fromRule?.currency_name || t('currencyGold'))
})
const ruleAttrsMeta = computed(() => (props.game as Record<string, unknown>)?.rule_attrs as Record<string, unknown> | Array<Record<string, unknown>> | undefined)

// Real backend plot_tracker & table_chronicle.pins (always safe arrays, never NaN!)
const quests = computed(() => (Array.isArray(props.game.plot_tracker?.quests) ? props.game.plot_tracker!.quests! : []))
const relations = computed(() => (Array.isArray(props.game.plot_tracker?.relations) ? props.game.plot_tracker!.relations! : []))
const decisions = computed(() => (Array.isArray(props.game.plot_tracker?.decisions) ? props.game.plot_tracker!.decisions! : []))
const plotTrackerCount = computed(() => quests.value.length + relations.value.length)
const pins = computed(() => (Array.isArray(props.game.table_chronicle?.pins) ? props.game.table_chronicle!.pins : []))
const pinTokens = computed(() => Number(props.game.table_chronicle?.pin_tokens || 0))
const pinCap = computed(() => Number(props.game.table_chronicle?.pin_token_cap || 0))
const pinPercent = computed(() => (pinCap.value > 0 ? Math.min(100, Math.round((pinTokens.value / pinCap.value) * 100)) : 0))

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
const galleryBlobUrls = ref<Record<string, string>>({})

async function loadGallery() {
  if (!props.gameKey) return
  try {
    const res = await gamesApi.generatedImages(props.gameKey)
    galleryImages.value = res.images || []
    for (const img of galleryImages.value) {
      if (!img.asset_id || galleryBlobUrls.value[img.asset_id]) continue
      void resolveAuthBlobUrl(`/generated-images/${encodeURIComponent(img.asset_id)}`)
        .then((url) => {
          galleryBlobUrls.value = { ...galleryBlobUrls.value, [img.asset_id]: url }
        })
        .catch(() => {})
    }
  } catch { /* ignore */ }
}

async function doGenerateRoundImage() {
  if (!props.gameKey) return
  illustrating.value = true
  try {
    await gamesApi.generateRoundImage(props.gameKey)
    toast.success(t('generateRoundIllustration'))
    await loadGallery()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    illustrating.value = false
  }
}

watch(
  () => [props.activeTab, props.gameKey],
  ([tab]) => {
    if (tab === 'scene') void loadGallery()
  },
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

        <!-- Gilded Character Dossier Card with Atmospheric Scene Backdrop -->
        <div class="relative overflow-hidden rounded-2xl border border-[var(--accent-border)]/70 bg-gradient-to-b from-[var(--bg-surface-2)] to-[var(--bg-surface-1)] p-3.5 space-y-3 shadow-md">
          <div
            v-if="sceneBackdropUrl"
            class="pointer-events-none absolute inset-x-0 top-0 h-20 bg-cover bg-center opacity-25"
            :style="{ backgroundImage: `url('${sceneBackdropUrl}')` }"
          />
          <div class="pointer-events-none absolute inset-x-0 top-0 h-20 bg-gradient-to-b from-transparent to-[var(--bg-surface-2)]" />
          <div class="relative z-10 flex items-center gap-3">
            <PortraitImage :portrait="activePlayer.character_sheet?.portrait" :rule-id="game.rule_id" :seed="activePlayer.user_id" :name="activePlayer.character_name" :size="44" class="ring-2 ring-[var(--accent-border)]/70" />
            <div class="min-w-0 flex-1">
              <h3 class="df-display text-[16px] font-bold text-[var(--text-primary)] truncate">{{ activePlayer.character_name }}</h3>
              <p class="text-[11.5px] text-[var(--text-muted)] truncate">
                {{ [activePlayer.character_sheet?.race, activePlayer.character_sheet?.class].filter(Boolean).join(' · ') || `Lv.${activePlayer.character_sheet?.level || 1}` }}
              </p>
            </div>
            <div class="flex flex-col items-end gap-1 shrink-0">
              <button
                type="button"
                class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[10.5px] font-bold text-[var(--accent-strong)] hover:brightness-115 cursor-pointer"
                @click="emit('open-edit-char', activePlayer)"
              >
                Lv.{{ activePlayer.character_sheet?.level || 1 }} · {{ t('editCharacterSheet') }}
              </button>
              <div class="flex items-center gap-2 text-[10.5px] font-mono text-[var(--text-secondary)]">
                <span v-if="activeSheet.ac || activeSheet.armor_class" class="inline-flex items-center gap-0.5">
                  <Shield class="h-3 w-3 text-[var(--info)]" />{{ activeSheet.ac || activeSheet.armor_class }}
                </span>
                <span v-if="currencyAmount !== undefined" class="inline-flex items-center gap-0.5 text-[var(--accent-strong)]">
                  <Coins class="h-3 w-3" />{{ currencyAmount }} {{ currencyUnit }}
                </span>
              </div>
            </div>
          </div>

          <!-- HP & Dynamic Rule Resources -->
          <div class="relative z-10 space-y-2">
            <div v-if="activePlayer.character_sheet?.max_hp" class="space-y-1">
              <div class="flex items-center justify-between text-[11.5px]">
                <span class="inline-flex items-center gap-1 text-[var(--text-muted)] font-semibold">
                  <Heart class="h-3 w-3 text-[var(--danger)]" /> HP
                </span>
                <span class="font-mono font-bold text-[var(--text-primary)] tabular-nums">
                  {{ activePlayer.character_sheet.hp }} / {{ activePlayer.character_sheet.max_hp }}
                </span>
              </div>
              <div class="h-2 rounded-full bg-[var(--bg-canvas)]/80 border border-[var(--border-subtle)] overflow-hidden">
                <div
                  class="h-full rounded-full transition-all"
                  :class="ratio(activePlayer.character_sheet.hp, activePlayer.character_sheet.max_hp) <= 25 ? 'bg-[var(--danger)]' : ratio(activePlayer.character_sheet.hp, activePlayer.character_sheet.max_hp) <= 55 ? 'bg-[var(--warning)]' : 'bg-[var(--success)]'"
                  :style="{ width: `${ratio(activePlayer.character_sheet.hp, activePlayer.character_sheet.max_hp)}%` }"
                />
              </div>
            </div>

            <div v-for="[resKey, resVal] in dynamicResources" :key="resKey" class="space-y-1">
              <div class="flex items-center justify-between text-[11.5px]">
                <span class="inline-flex items-center gap-1 text-[var(--text-muted)] font-semibold uppercase">
                  <Sparkles class="h-3 w-3 text-[var(--info)]" /> {{ resKey }}
                </span>
                <span class="font-mono font-bold text-[var(--text-primary)] tabular-nums">
                  {{ resVal.current ?? 0 }}<span v-if="resVal.max !== undefined"> / {{ resVal.max }}</span>
                </span>
              </div>
              <div v-if="resVal.max" class="h-1.5 rounded-full bg-[var(--bg-canvas)]/80 overflow-hidden">
                <div class="h-full rounded-full bg-[var(--info)]" :style="{ width: `${ratio(resVal.current, resVal.max)}%` }" />
              </div>
            </div>
          </div>

          <div v-if="activeConditions.length" class="flex flex-wrap gap-1">
            <span
              v-for="cond in activeConditions"
              :key="cond"
              class="px-2 py-0.5 rounded-md bg-[var(--warning-soft)] border border-[color-mix(in_srgb,var(--warning)_35%,transparent)] text-[10.5px] font-medium text-[var(--warning)]"
            >
              {{ cond }}
            </span>
          </div>

          <div v-if="activePlayer.character_sheet?.attributes" class="grid grid-cols-3 gap-1.5 pt-1">
            <div
              v-for="(val, key) in activePlayer.character_sheet.attributes"
              :key="key"
              class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-2 py-1.5 text-center"
            >
              <div class="text-[10px] font-semibold tracking-wider text-[var(--text-muted)]">{{ localizeAttrKey(String(key), t, ruleAttrsMeta) }}</div>
              <div class="df-display text-[15px] font-bold text-[var(--text-primary)] tabular-nums">{{ val }}</div>
            </div>
          </div>
        </div>

        <!-- Accordions: Skills / Quests & Plot / Perceptions / Map / Items / Pinned Memories -->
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
              <span
                v-for="(sk, i) in activeSkills"
                :key="i"
                :title="sk.effect || ''"
                class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]"
              >
                {{ sk.name }}<strong v-if="sk.value !== undefined" class="ml-1 font-mono text-[var(--accent-strong)]">{{ sk.value }}</strong>
              </span>
            </div>
          </section>

          <!-- Real Plot Tracker: Quests + Relations + Decisions -->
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

          <!-- Real Private Messages / Perceptions -->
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
              <div
                v-for="(item, i) in [...privateMessages].reverse().slice(0, 6)"
                :key="item.id || i"
                class="rounded-lg px-2.5 py-1.5 text-xs"
                :class="i === 0 ? 'bg-[var(--accent-soft)]/50 border border-[var(--accent-border)]/50 text-[var(--text-primary)]' : 'text-[var(--text-secondary)]'"
              >
                <span v-if="item.round" class="font-mono text-[10.5px] text-[var(--text-muted)] mr-1">R{{ item.round }}</span>
                {{ item.text }}
              </div>
            </div>
          </section>

          <!-- Quick Scene Map Mini Preview Card -->
          <section class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/35 overflow-hidden">
            <button type="button" class="w-full px-3 py-2.5 flex items-center justify-between gap-2 text-left hover:brightness-110 cursor-pointer" @click="emit('open-board')">
              <div class="min-w-0">
                <span class="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--accent-strong)]">
                  <Map class="h-3.5 w-3.5 shrink-0" /><span>{{ t('sceneMap') }}</span>
                </span>
                <p v-if="game.scene" class="text-[11px] text-[var(--text-secondary)] truncate mt-0.5">{{ game.scene }}</p>
              </div>
              <span class="text-[11px] font-medium text-[var(--accent-strong)] shrink-0">{{ t('open') }} ↗</span>
            </button>
          </section>

          <!-- Grouped Equipment / Inventory / Key Items -->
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
                  ★ {{ item.name }}
                </span>
              </div>
            </div>
          </section>

          <!-- Real table_chronicle.pins with Budget Bar, Jump-to-Round, Delete & Quick Add -->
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
                  <div
                    class="h-full rounded-full"
                    :class="pinPercent >= 90 ? 'bg-[var(--danger)]' : pinPercent >= 70 ? 'bg-[var(--warning)]' : 'bg-[var(--accent)]'"
                    :style="{ width: `${pinPercent}%` }"
                  />
                </div>
              </div>
              <p v-if="!pins.length" class="text-[11.5px] text-[var(--text-muted)]">{{ t('none') }}</p>
              <div v-for="pin in pins" :key="pin.id" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 space-y-1 text-xs">
                <div class="flex items-center justify-between gap-2">
                  <button
                    type="button"
                    class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10.5px] font-mono text-[var(--accent-strong)] hover:brightness-115 cursor-pointer"
                    @click="emit('jump-round', pin.round)"
                  >
                    R{{ pin.round }}
                  </button>
                  <button
                    type="button"
                    class="text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer"
                    @click="emit('delete-pin', pin.id)"
                  >
                    <Trash2 class="h-3 w-3" />
                  </button>
                </div>
                <p class="text-[var(--text-secondary)] leading-relaxed">{{ pin.text }}</p>
              </div>
              <div class="flex gap-1.5 pt-1">
                <input
                  v-model="quickPinText"
                  type="text"
                  :placeholder="t('pinToMemory')"
                  class="h-7 flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)] outline-none"
                  @keydown.enter.prevent="submitQuickPin"
                />
                <button
                  type="button"
                  :disabled="!quickPinText.trim()"
                  class="h-7 w-7 rounded-lg bg-[var(--accent)] text-[var(--accent-fg)] grid place-items-center disabled:opacity-40 cursor-pointer"
                  @click="submitQuickPin"
                >
                  <Plus class="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </section>
        </div>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)]">{{ t('noCharacters') }}</p>
    </template>

    <!-- PARTY TAB -->
    <template v-else-if="activeTab === 'party'">
      <div class="flex items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
        <span class="text-xs font-semibold text-[var(--text-secondary)] inline-flex items-center gap-1.5">
          <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          {{ t('party') }} ({{ players.length }})
        </span>
        <button
          type="button"
          class="hidden lg:inline-flex h-7 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] items-center gap-1 cursor-pointer"
          @click="emit('toggle-party-split')"
        >
          <SplitSquareHorizontal class="h-3.5 w-3.5" />
          <span>{{ partySplitOpposite ? t('dockBack') : t('splitToOppositeSide') }}</span>
        </button>
      </div>

      <div class="space-y-2.5">
        <article
          v-for="p in players"
          :key="p.user_id"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="min-w-0">
              <strong class="block df-display text-[14px] font-bold text-[var(--text-primary)] truncate">{{ p.character_name }}</strong>
              <span class="text-[11px] text-[var(--text-muted)] truncate">
                {{ game.table_surface?.actor_summaries?.[p.user_id]?.subtitle || [p.character_sheet?.race, p.character_sheet?.class].filter(Boolean).join(' · ') }}
              </span>
            </div>
            <div class="flex items-center gap-1 shrink-0">
              <span v-if="p.control?.mode && p.control.mode !== 'human'" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--info-soft)] text-[var(--info)] font-mono uppercase">
                {{ p.control.mode }}
              </span>
              <span class="text-[10.5px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">
                Lv.{{ p.character_sheet?.level || 1 }}
              </span>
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

      <!-- NPC Bonds if present -->
      <div v-if="game.bonds?.length" class="space-y-2 pt-3 border-t border-[var(--border-subtle)]">
        <h4 class="text-xs font-semibold text-[var(--text-secondary)]">NPC ({{ game.bonds.length }})</h4>
        <div v-for="(b, i) in game.bonds" :key="i" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2 text-xs flex items-center justify-between gap-2">
          <span class="font-medium text-[var(--text-primary)] truncate">{{ b.name }}</span>
          <span class="px-2 py-0.5 rounded bg-[var(--accent-soft)] text-[10.5px] text-[var(--accent-strong)] shrink-0">{{ b.tier }}</span>
        </div>
      </div>
    </template>

    <!-- SCENE TAB (3 Sub-tabs: Locations / Tactical Scenes / Gallery with Lightbox) -->
    <template v-else-if="activeTab === 'scene'">
      <div class="space-y-3.5">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-1.5">
          <h3 class="text-[10.5px] font-bold uppercase tracking-wider text-[var(--accent-strong)]">{{ t('currentScene') }}</h3>
          <p class="text-[13px] text-[var(--text-primary)] leading-relaxed">{{ game.scene || game.world_name }}</p>
        </div>

        <div class="grid grid-cols-3 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-[11px]">
          <button
            type="button"
            class="h-7 rounded-lg font-medium transition-colors cursor-pointer"
            :class="sceneSubTab === 'locations' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
            @click="sceneSubTab = 'locations'"
          >
            {{ t('sceneTabLocations') }}
          </button>
          <button
            type="button"
            class="h-7 rounded-lg font-medium transition-colors cursor-pointer"
            :class="sceneSubTab === 'tactical' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
            @click="sceneSubTab = 'tactical'"
          >
            {{ t('sceneTabTactical') }}
          </button>
          <button
            type="button"
            class="h-7 rounded-lg font-medium transition-colors cursor-pointer"
            :class="sceneSubTab === 'gallery' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
            @click="sceneSubTab = 'gallery'"
          >
            {{ t('sceneTabGallery') }} ({{ galleryImages.length }})
          </button>
        </div>

        <template v-if="sceneSubTab === 'locations'">
          <MapGraphPanel :game-key="gameKey" :current-scene="game.scene" compact @traveled="emit('traveled')" />
          <button
            type="button"
            class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs text-[var(--text-secondary)] hover:text-[var(--accent-strong)] hover:border-[var(--accent-border)] cursor-pointer"
            @click="emit('open-map-page')"
          >
            {{ t('open') }} ↗
          </button>
        </template>

        <template v-else-if="sceneSubTab === 'tactical'">
          <button
            type="button"
            class="w-full h-9 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center justify-center gap-1.5 cursor-pointer hover:brightness-110"
            @click="emit('open-board')"
          >
            <Map class="h-4 w-4" />
            <span>{{ t('openTacticalBoard') }}</span>
          </button>
          <div v-if="scenes?.length" class="space-y-2">
            <article
              v-for="sc in scenes"
              :key="sc.canonical_id"
              class="rounded-xl border p-3 flex items-center justify-between gap-2"
              :class="activeSceneId === sc.canonical_id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/50' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70'"
            >
              <div class="min-w-0">
                <strong class="block text-xs text-[var(--text-primary)] truncate">{{ sc.display_name || sc.canonical_id }}</strong>
                <span class="text-[10.5px] font-mono text-[var(--text-muted)]">{{ Object.keys(sc.placeables?.tokens || {}).length }}</span>
              </div>
              <button
                type="button"
                class="h-7 px-2.5 rounded-lg border border-[var(--accent-border)] bg-[var(--bg-surface-1)] text-[11px] font-medium text-[var(--accent-strong)] cursor-pointer shrink-0"
                @click="emit('select-scene', sc.canonical_id)"
              >
                {{ t('open') }}
              </button>
            </article>
          </div>
          <p v-else class="text-xs text-[var(--text-muted)] text-center py-4">{{ t('noTacticalSceneYet') }}</p>
        </template>

        <template v-else>
          <div class="grid grid-cols-1 gap-2">
            <button
              type="button"
              :disabled="busy"
              class="w-full h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] inline-flex items-center justify-center gap-1.5 hover:border-[var(--accent-border)] cursor-pointer disabled:opacity-50"
              @click="emit('generate-scene-art')"
            >
              <ImagePlus class="h-4 w-4 text-[var(--accent-strong)]" />
              <span>{{ t('generateSceneArt') }}</span>
            </button>
            <button
              type="button"
              :disabled="busy || illustrating"
              class="w-full h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] inline-flex items-center justify-center gap-1.5 hover:border-[var(--accent-border)] cursor-pointer disabled:opacity-50"
              @click="doGenerateRoundImage"
            >
              <Image class="h-4 w-4 text-[var(--accent-strong)]" />
              <span>{{ t('generateRoundIllustration') }}</span>
            </button>
          </div>

          <div v-if="galleryImages.length" class="grid grid-cols-2 gap-2 pt-1">
            <button
              v-for="img in galleryImages"
              :key="img.asset_id"
              type="button"
              class="group relative aspect-video rounded-xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-border)] bg-[var(--bg-surface-2)] cursor-pointer"
              @click="openGalleryImage(img)"
            >
              <img
                v-if="galleryBlobUrls[img.asset_id]"
                :src="galleryBlobUrls[img.asset_id]"
                :alt="img.prompt || img.asset_id"
                class="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
              />
              <span v-if="img.round" class="absolute bottom-1 right-1 px-1.5 py-0.5 rounded bg-black/70 text-[10px] font-mono text-white">
                #{{ img.round }}
              </span>
            </button>
          </div>
          <p v-else class="text-xs text-[var(--text-muted)] text-center py-4">{{ t('none') }}</p>
        </template>

        <div v-if="npcs.length" class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
          <h4 class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('loreTypeNpc') }} ({{ npcs.length }})</h4>
          <div
            v-for="(npc, i) in npcs"
            :key="String(npc.id || i)"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3"
          >
            <div class="text-xs font-bold text-[var(--text-primary)]">{{ npc.character_name || npc.name }}</div>
            <div v-if="npc.description || npc.role" class="text-[11px] text-[var(--text-muted)] mt-0.5 line-clamp-2">{{ npc.description || npc.role }}</div>
          </div>
        </div>
      </div>

      <DfImageLightbox :src="lightboxSrc" :alt="lightboxAlt" @close="lightboxSrc = ''" />
    </template>

    <!-- GM WORKBENCH TAB -->
    <template v-else>
      <div class="space-y-2">
        <div class="flex items-center gap-1.5 text-xs font-semibold text-[var(--accent-strong)] pb-2 border-b border-[var(--border-subtle)]">
          <Wrench class="h-3.5 w-3.5" />
          <span>{{ t('gmWorkbench') }}</span>
        </div>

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
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-recap')">
          <ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('storyRecap') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-invite')">
          <Share2 class="h-3.5 w-3.5 text-[var(--info)]" />
          <span>{{ t('multiplayerInvite') }}</span>
        </button>

        <div class="my-2 df-ornate-divider" />

        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-memory')">
          <Brain class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('memoryVault') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-characters')">
          <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('characterManagement') }}</span>
        </button>
        <button type="button" class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] flex items-center gap-2 hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-lorebook')">
          <BookMarked class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('lorebook') }}</span>
        </button>
      </div>
    </template>
  </div>
</template>
