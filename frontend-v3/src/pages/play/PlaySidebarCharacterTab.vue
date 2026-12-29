<script setup lang="ts">
import { computed, watch } from 'vue'
import { BookMarked, ChevronDown, ChevronRight, Eye, Map, Pin, Plus, ReceiptText, ScrollText, Sparkles, Trash2 } from 'lucide-vue-next'
import ListExpandToggle from '@/components/common/ListExpandToggle.vue'
import CharacterDossierCard from './CharacterDossierCard.vue'
import CharacterSheetBlocks from '@/features/views/game/CharacterSheetBlocks.vue'
import { readPaymentHistory } from '@/features/play-panels/paymentHistory'
import type { GameDetail, PlayerSeat, PlotDecisionItem, PlotQuestItem, PlotRelationItem, PrivateMessage } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  game: GameDetail
  players: PlayerSeat[]
  privateMessages: PrivateMessage[]
  ruleAttrs?: Array<Record<string, unknown>>
  sceneBackdropUrl?: string
  activeUserId?: string
  viewingUserId?: string
  isGm?: boolean
  readonly?: boolean
}>(), {
  isGm: false,
  readonly: false,
})

const emit = defineEmits<{
  'select-user': [userId: string]
  'open-edit-char': [player: PlayerSeat]
  'open-dossier': [player: PlayerSeat]
  'open-map-page': []
  'open-payment-history': []
  'jump-round': [round: number]
  'add-pin': [text: string, round: number]
  'delete-pin': [pinId: string]
  refresh: []
}>()

const selectedSeatIndex = defineModel<number>('selectedSeatIndex', { required: true })
const openAccordion = defineModel<Record<string, boolean>>('openAccordion', { required: true })
const quickPinText = defineModel<string>('quickPinText', { required: true })
const skillsExpanded = defineModel<boolean>('skillsExpanded', { required: true })
const inventoryExpanded = defineModel<boolean>('inventoryExpanded', { required: true })

const { t } = useAppLocale()
const activePlayer = computed<PlayerSeat | null>(() => {
  const targetUid = props.viewingUserId || props.activeUserId
  if (targetUid) {
    const byId = props.players?.find(p => p.user_id === targetUid)
    if (byId) return byId
  }
  return props.players?.[selectedSeatIndex.value] || props.players?.[0] || null
})
const canEditActivePlayer = computed(() => !props.readonly && Boolean(
  activePlayer.value && (props.isGm || activePlayer.value.user_id === props.activeUserId),
))
const paymentHistoryRecords = computed(() => readPaymentHistory(props.game))

function toggleAcc(key: string) {
  openAccordion.value[key] = !openAccordion.value[key]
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
const SIDEBAR_LIST_LIMIT = 8
const visibleSkills = computed(() => (skillsExpanded.value ? activeSkills.value : activeSkills.value.slice(0, SIDEBAR_LIST_LIMIT)))
const visibleEquipment = computed(() => (inventoryExpanded.value ? activeEquipment.value : activeEquipment.value.slice(0, SIDEBAR_LIST_LIMIT)))
const visibleInventory = computed(() => (inventoryExpanded.value ? activeInventory.value : activeInventory.value.slice(0, SIDEBAR_LIST_LIMIT)))
const visibleKeyItems = computed(() => (inventoryExpanded.value ? activeKeyItems.value : activeKeyItems.value.slice(0, SIDEBAR_LIST_LIMIT)))
const inventoryHasOverflow = computed(() => (
  activeEquipment.value.length > SIDEBAR_LIST_LIMIT
  || activeInventory.value.length > SIDEBAR_LIST_LIMIT
  || activeKeyItems.value.length > SIDEBAR_LIST_LIMIT
))

function toRecordList<T>(raw: unknown): T[] {
  if (Array.isArray(raw)) return raw as T[]
  if (raw && typeof raw === 'object') return Object.values(raw as Record<string, T>)
  return []
}

const quests = computed<PlotQuestItem[]>(() => toRecordList<PlotQuestItem>(props.game.plot_tracker?.quests))
const relations = computed<PlotRelationItem[]>(() => toRecordList<PlotRelationItem>(props.game.plot_tracker?.relations))
const decisions = computed<PlotDecisionItem[]>(() => toRecordList<PlotDecisionItem>(props.game.plot_tracker?.decisions))
const plotTrackerCount = computed(() => quests.value.length + relations.value.length)

function decisionRound(d: PlotDecisionItem): number | null {
  const raw = d.round_number ?? d.round
  return typeof raw === 'number' && Number.isFinite(raw) ? raw : null
}
const pins = computed(() => (Array.isArray(props.game.table_chronicle?.pins) ? props.game.table_chronicle!.pins! : []))
const pinTokens = computed(() => Number(props.game.table_chronicle?.pin_tokens || 0))
const pinCap = computed(() => Number(props.game.table_chronicle?.pin_token_cap || 0))
const pinPercent = computed(() => (pinCap.value > 0 ? Math.min(100, Math.round((pinTokens.value / pinCap.value) * 100)) : 0))

function submitQuickPin() {
  const txt = quickPinText.value.trim()
  if (!txt) return
  emit('add-pin', txt, Number(props.game.round_number || 1))
  quickPinText.value = ''
}

watch(() => activePlayer.value?.user_id, () => {
  skillsExpanded.value = false
  inventoryExpanded.value = false
})
</script>

<template>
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
      :can-edit="canEditActivePlayer"
      :seat-chip="activePlayer.user_id === activeUserId ? t('dossierYouChip') : undefined"
      @edit="emit('open-edit-char', $event)"
      @expand="emit('open-dossier', $event)"
    />

    <slot v-if="activePlayer.user_id === activeUserId" name="status" />

    <button
      type="button"
      data-testid="open-payment-history"
      class="w-full h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-xs font-medium text-[var(--text-primary)] flex items-center justify-between hover:border-[var(--accent-border)] hover:bg-[var(--bg-hover)] cursor-pointer"
      @click="emit('open-payment-history')"
    >
      <span class="inline-flex items-center gap-2">
        <ReceiptText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('paymentHistoryTitle') }}</span>
      </span>
      <span class="inline-flex items-center gap-1.5 text-[var(--text-muted)]">
        <span class="px-1.5 rounded-full bg-[var(--bg-surface-3)] text-[10.5px] tabular-nums">{{ paymentHistoryRecords.length }}</span>
        <ChevronRight class="h-3.5 w-3.5" />
      </span>
    </button>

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
        <div v-if="openAccordion.skills" class="px-3 pb-2.5 pt-1.5 border-t border-[var(--border-subtle)] space-y-1.5">
          <div class="flex flex-wrap gap-1.5">
            <span v-for="(sk, i) in visibleSkills" :key="i" :title="sk.effect || ''" class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
              {{ sk.name }}<strong v-if="sk.value !== undefined" class="ml-1 font-mono text-[var(--accent-strong)]">{{ sk.value }}</strong>
            </span>
          </div>
          <ListExpandToggle
            v-if="activeSkills.length > SIDEBAR_LIST_LIMIT"
            :total="activeSkills.length"
            :expanded="skillsExpanded"
            @toggle="skillsExpanded = !skillsExpanded"
          />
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
          <div v-for="(q, i) in quests" :key="q.id || q.quest_id || i" class="text-xs">
            <div class="font-medium text-[var(--text-primary)]">{{ q.title || q.name }}</div>
            <div v-if="q.progress || q.status" class="text-[11px] text-[var(--text-muted)]">{{ q.progress || q.status }}</div>
          </div>
          <div v-if="relations.length" class="pt-1.5 border-t border-[var(--border-subtle)]/60 space-y-1">
            <div v-for="(r, i) in relations" :key="i" class="text-[11.5px] flex items-center justify-between gap-2">
              <span class="font-medium text-[var(--text-primary)] truncate">{{ r.npc_name || r.name || r.npc }}</span>
              <span class="text-[10.5px] text-[var(--accent-strong)] shrink-0">{{ r.tier || r.attitude || r.status }}</span>
            </div>
          </div>
          <div v-if="decisions.length" class="pt-1.5 border-t border-[var(--border-subtle)]/60 space-y-1">
            <p v-for="(d, i) in decisions.slice(-5)" :key="i" class="text-[11px] text-[var(--text-secondary)]">
              <span v-if="decisionRound(d) !== null" class="font-mono text-[var(--text-muted)] mr-1">R{{ decisionRound(d) }}</span>{{ d.description || d.text || d.summary }}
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
            <span v-for="(item, i) in visibleEquipment" :key="`eq-${i}`" :title="item.effect || item.damage_dice || ''" class="px-2 py-0.5 rounded-md bg-[var(--accent-soft)] border border-[var(--accent-border)]/50 text-[11px] text-[var(--accent-strong)]">
              {{ item.name }}<span v-if="item.damage_dice" class="ml-1 font-mono opacity-80">{{ item.damage_dice }}</span>
            </span>
          </div>
          <div v-if="activeInventory.length" class="flex flex-wrap gap-1.5">
            <span v-for="(item, i) in visibleInventory" :key="`inv-${i}`" :title="item.effect || ''" class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
              {{ item.name }}<span v-if="item.qty && item.qty > 1" class="ml-1 font-mono text-[var(--text-muted)]">×{{ item.qty }}</span>
            </span>
          </div>
          <div v-if="activeKeyItems.length" class="flex flex-wrap gap-1.5">
            <span v-for="(item, i) in visibleKeyItems" :key="`ki-${i}`" :title="item.note || item.effect || ''" class="px-2 py-0.5 rounded-md bg-[var(--info-soft)] text-[11px] text-[var(--info)]">
              {{ item.name }}
            </span>
          </div>
          <ListExpandToggle
            v-if="inventoryHasOverflow"
            :total="totalItemCount"
            :expanded="inventoryExpanded"
            @toggle="inventoryExpanded = !inventoryExpanded"
          />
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
              <button v-if="isGm" type="button" class="text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="emit('delete-pin', pin.id)" :aria-label="t('deletePinnedMemory')"><Trash2 class="h-3 w-3" /></button>
            </div>
            <p class="text-[var(--text-secondary)] leading-relaxed">{{ pin.text }}</p>
          </div>
          <div v-if="isGm" class="flex gap-1.5 pt-1">
            <input v-model="quickPinText" type="text" :placeholder="t('pinToMemory')" class="h-7 flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)] outline-none" @keydown.enter.prevent="submitQuickPin">
            <button type="button" :disabled="!quickPinText.trim()" class="h-7 w-7 rounded-lg bg-[var(--accent)] text-[var(--accent-fg)] grid place-items-center disabled:opacity-40 cursor-pointer" @click="submitQuickPin" :aria-label="t('pinToMemory')"><Plus class="h-3.5 w-3.5" /></button>
          </div>
        </div>
      </section>

      <CharacterSheetBlocks v-if="game?.game_key" :game-key="game.game_key" @updated="emit('refresh')" />
    </div>
  </div>
  <p v-else class="text-xs text-[var(--text-muted)]">{{ t('noCharacters') }}</p>
</template>
