<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown, ChevronUp, Flag, Square, Swords, X } from 'lucide-vue-next'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { PlayerSeat } from '@/api/types'
import { errorMessage } from '@/api/client'
import { coc7Api, type Coc7ChaseState, type Coc7CombatState } from '@/api/modules/coc7'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfTabs from '@/components/ui/DfTabs.vue'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import Coc7ChasePanel from './Coc7ChasePanel.vue'
import Coc7CombatPanel from './Coc7CombatPanel.vue'
import Coc7StartChaseModal from './Coc7StartChaseModal.vue'
import Coc7StartCombatModal from './Coc7StartCombatModal.vue'

const props = withDefaults(defineProps<{
  gameKey: string
  players: PlayerSeat[]
  activeUserId: string
  viewerQuery?: PlayViewerQuery
  isGm?: boolean
  readonly?: boolean
  refreshVersion?: number
  roundNumber?: number
  command?: { id: string; seq: number } | null
}>(), {
  isGm: false,
  readonly: false,
  refreshVersion: 0,
  roundNumber: 0,
  command: null,
})

const emit = defineEmits<{
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const combat = ref<Coc7CombatState | null>(null)
const chase = ref<Coc7ChaseState | null>(null)
const busy = ref(false)
const collapsed = ref(false)
const activeTab = ref('combat')
const dismissedCombatId = ref('')
const dismissedChaseId = ref('')
const startCombatOpen = ref(false)
const startChaseOpen = ref(false)
const lastHandledCommandSeq = ref(0)

let epoch = 0
let actionEpoch = 0
let unmounted = false

function dismissStorageKey(gameKey: string): string {
  return `diceframe:coc7:dismissed:${gameKey}`
}

function loadDismissedIds(gameKey: string) {
  dismissedCombatId.value = ''
  dismissedChaseId.value = ''
  if (!gameKey) return
  try {
    const raw = localStorage.getItem(dismissStorageKey(gameKey))
    if (!raw) return
    const parsed = JSON.parse(raw) as Record<string, unknown>
    if (typeof parsed.combatId === 'string') dismissedCombatId.value = parsed.combatId
    if (typeof parsed.chaseId === 'string') dismissedChaseId.value = parsed.chaseId
  } catch { /* ignore storage errors */ }
}

function saveDismissedIds() {
  if (!props.gameKey) return
  try {
    localStorage.setItem(dismissStorageKey(props.gameKey), JSON.stringify({
      combatId: dismissedCombatId.value,
      chaseId: dismissedChaseId.value,
    }))
  } catch { /* ignore storage errors */ }
}

const combatActive = computed(() => Boolean(combat.value?.active))
const chaseActive = computed(() => Boolean(chase.value?.active))
const hasActiveEncounter = computed(() => combatActive.value || chaseActive.value)

const showEndedCombat = computed(() => {
  const c = combat.value
  if (!c || c.active || !c.combat_id) return false
  if (c.combat_id === dismissedCombatId.value) return false
  return Boolean(c.log?.length || c.outcome)
})

const showEndedChase = computed(() => {
  const ch = chase.value
  if (!ch || ch.active || !ch.chase_id) return false
  if (ch.chase_id === dismissedChaseId.value) return false
  return Boolean(ch.log?.length || ch.outcome)
})

const showCombatPanel = computed(() => combatActive.value || showEndedCombat.value)
const showChasePanel = computed(() => chaseActive.value || showEndedChase.value)
const hasRecentSummary = computed(() => !hasActiveEncounter.value && (showEndedCombat.value || showEndedChase.value))
const showConsole = computed(() => showCombatPanel.value || showChasePanel.value)
const activeTabIsLive = computed(() => (activeTab.value === 'chase' ? chaseActive.value : combatActive.value))

const tabItems = computed(() => {
  const items: Array<{ id: string; label: string; icon: typeof Swords }> = []
  if (showCombatPanel.value) items.push({ id: 'combat', label: t('coc7EncounterTabCombat'), icon: Swords })
  if (showChasePanel.value) items.push({ id: 'chase', label: t('coc7EncounterTabChase'), icon: Flag })
  return items
})

function syncActiveTab() {
  if (combatActive.value && !chaseActive.value) {
    activeTab.value = 'combat'
  } else if (chaseActive.value && !combatActive.value) {
    activeTab.value = 'chase'
  } else if (activeTab.value === 'combat' && !showCombatPanel.value && showChasePanel.value) {
    activeTab.value = 'chase'
  } else if (activeTab.value === 'chase' && !showChasePanel.value && showCombatPanel.value) {
    activeTab.value = 'combat'
  }
}

async function refresh() {
  if (!props.gameKey) return
  const myEpoch = ++epoch
  try {
    const res = await coc7Api.getStatus(props.gameKey, props.viewerQuery)
    if (unmounted || myEpoch !== epoch) return
    combat.value = res.coc7?.combat ?? null
    chase.value = res.coc7?.chase ?? null
    syncActiveTab()
  } catch {
    if (unmounted || myEpoch !== epoch) return
  }
}

async function runAction(action: string, payload: Record<string, unknown> = {}) {
  if (!props.gameKey || busy.value) return
  const reqGameKey = props.gameKey
  const myActionEpoch = ++actionEpoch
  epoch += 1
  busy.value = true
  try {
    const res = await coc7Api.encounterAction(reqGameKey, action, payload, props.viewerQuery)
    if (unmounted || myActionEpoch !== actionEpoch || props.gameKey !== reqGameKey) return
    epoch += 1
    if (res.coc7) {
      combat.value = res.coc7.combat ?? null
      chase.value = res.coc7.chase ?? null
      if (action === 'combat_start' && combat.value?.combat_id && dismissedCombatId.value === combat.value.combat_id) {
        dismissedCombatId.value = ''
        saveDismissedIds()
      }
      if (action === 'chase_start' && chase.value?.chase_id && dismissedChaseId.value === chase.value.chase_id) {
        dismissedChaseId.value = ''
        saveDismissedIds()
      }
      syncActiveTab()
    } else {
      await refresh()
      if (unmounted || myActionEpoch !== actionEpoch || props.gameKey !== reqGameKey) return
    }
    if (action === 'combat_start') {
      startCombatOpen.value = false
      collapsed.value = false
      activeTab.value = 'combat'
    } else if (action === 'chase_start') {
      startChaseOpen.value = false
      collapsed.value = false
      activeTab.value = 'chase'
    }
    emit('refresh')
  } catch (err) {
    if (unmounted || myActionEpoch !== actionEpoch || props.gameKey !== reqGameKey) return
    toast.error(errorMessage(err))
    await refresh()
  } finally {
    if (!unmounted && myActionEpoch === actionEpoch) {
      busy.value = false
    }
  }
}

async function handleEndCurrent() {
  const isChase = activeTab.value === 'chase' && chaseActive.value
  const ok = await toast.confirm({
    title: isChase ? t('coc7EndChaseTitle') : t('coc7EndCombatTitle'),
    content: isChase ? t('coc7EndChaseConfirm') : t('coc7EndCombatConfirm'),
    danger: true,
  })
  if (!ok) return
  await runAction(isChase ? 'chase_end' : 'combat_end', {})
}

function dismissSummary() {
  if (activeTab.value === 'chase' && chase.value && !chase.value.active && chase.value.chase_id) {
    dismissedChaseId.value = chase.value.chase_id
  } else if (combat.value && !combat.value.active && combat.value.combat_id) {
    dismissedCombatId.value = combat.value.combat_id
  }
  saveDismissedIds()
  syncActiveTab()
}

function dismissEndedEncounters() {
  let changed = false
  if (combat.value && !combat.value.active && combat.value.combat_id && dismissedCombatId.value !== combat.value.combat_id) {
    dismissedCombatId.value = combat.value.combat_id
    changed = true
  }
  if (chase.value && !chase.value.active && chase.value.chase_id && dismissedChaseId.value !== chase.value.chase_id) {
    dismissedChaseId.value = chase.value.chase_id
    changed = true
  }
  if (changed) {
    saveDismissedIds()
    syncActiveTab()
  }
}

const currentHeadline = computed(() => {
  if (activeTab.value === 'chase' && chase.value) {
    const modeText = chase.value.mode === 'vehicle' ? t('coc7ChaseModeVehicle') : t('coc7ChaseModeOnFoot')
    if (!chase.value.active) return `${t('coc7EncounterTabChase')} · ${modeText}`
    const actor = chase.value.current_actor_id
      ? chase.value.participants?.[chase.value.current_actor_id]?.name || chase.value.current_actor_id
      : '—'
    return t('coc7ChaseHeadline', { round: chase.value.round, mode: modeText, actor })
  }
  if (combat.value) {
    if (!combat.value.active) return t('coc7CombatEndedHeadline')
    if (combat.value.pending_defense) {
      const def = combat.value.participants?.[combat.value.pending_defense.defender_id]?.name
        || combat.value.pending_defense.defender_id
      return t('coc7CombatDefendHeadline', { round: combat.value.round, defender: def })
    }
    const actor = combat.value.current_actor_id
      ? combat.value.participants?.[combat.value.current_actor_id]?.name || combat.value.current_actor_id
      : '—'
    return t('coc7CombatHeadline', { round: combat.value.round, actor })
  }
  return ''
})

const highlightActive = computed(() => {
  if (activeTab.value === 'combat' && combat.value?.active) {
    return combat.value.viewer_role === 'acting' || combat.value.viewer_role === 'defending'
  }
  if (activeTab.value === 'chase' && chase.value?.active) {
    return chase.value.viewer_role === 'acting'
  }
  return false
})

watch(highlightActive, (active) => {
  if (active) collapsed.value = false
})

watch(
  [() => props.gameKey, () => props.viewerQuery?.user, () => props.viewerQuery?.share],
  ([nextGameKey], prev) => {
    const prevGameKey = prev?.[0]
    epoch += 1
    actionEpoch += 1
    busy.value = false
    if (nextGameKey !== prevGameKey) {
      lastHandledCommandSeq.value = 0
    }
    combat.value = null
    chase.value = null
    startCombatOpen.value = false
    startChaseOpen.value = false
    loadDismissedIds(nextGameKey)
    void refresh()
  },
  { immediate: true },
)

watch(() => props.refreshVersion, (next, prev) => {
  if (next !== prev) void refresh()
})

watch(() => props.roundNumber, (next, prev) => {
  if (typeof prev === 'number' && prev > 0 && typeof next === 'number' && next > prev) {
    dismissEndedEncounters()
  }
})

watch(
  () => props.command?.seq,
  () => {
    const cmd = props.command
    if (!cmd) {
      lastHandledCommandSeq.value = 0
      return
    }
    if (cmd.seq <= lastHandledCommandSeq.value) return
    lastHandledCommandSeq.value = cmd.seq
    if (!props.isGm || props.readonly) return
    if (cmd.id === 'open_combat' && !combatActive.value) startCombatOpen.value = true
    else if (cmd.id === 'open_chase' && !chaseActive.value) startChaseOpen.value = true
  },
  { immediate: true },
)

watch(
  () => !props.isGm || props.readonly,
  (locked) => {
    if (locked) {
      startCombatOpen.value = false
      startChaseOpen.value = false
    }
  },
)

onBeforeUnmount(() => {
  unmounted = true
  epoch += 1
  actionEpoch += 1
})
</script>

<template>
  <div v-if="showConsole" class="shrink-0 px-4 md:px-6 pt-2" data-testid="coc7-encounter-dock">
    <!-- Active or Recently Ended Encounter Console -->
    <section
      class="mx-auto w-full max-w-[840px] rounded-2xl border shadow-sm overflow-hidden"
      :class="highlightActive
        ? 'border-[var(--accent-strong)] bg-[var(--bg-surface-1)]'
        : 'border-[var(--border-default)] bg-[var(--bg-surface-1)]/95'"
    >
      <header class="px-3.5 py-2.5 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0 flex-1">
          <DfBadge :variant="activeTabIsLive ? (highlightActive ? 'accent' : 'info') : 'neutral'" dot>
            {{ activeTabIsLive ? t('coc7EncounterLiveBadge') : t('coc7EncounterEndedBadge') }}
          </DfBadge>
          <span class="text-xs font-semibold text-[var(--text-primary)] truncate">{{ currentHeadline }}</span>
        </div>

        <div class="flex flex-wrap items-center gap-1.5 shrink-0">
          <DfTabs v-if="tabItems.length > 1" v-model="activeTab" :items="tabItems" size="xs" />

          <template v-if="isGm && !readonly">
            <DfButton
              v-if="!combatActive"
              size="xs"
              variant="outline"
              data-testid="coc7-open-start-combat"
              @click="startCombatOpen = true"
            >
              <Swords class="h-3.5 w-3.5" />
              <span>{{ t('coc7StartCombatBtn') }}</span>
            </DfButton>
            <DfButton
              v-if="!chaseActive"
              size="xs"
              variant="outline"
              data-testid="coc7-open-start-chase"
              @click="startChaseOpen = true"
            >
              <Flag class="h-3.5 w-3.5" />
              <span>{{ t('coc7StartChaseBtn') }}</span>
            </DfButton>
            <DfButton
              v-if="(activeTab === 'combat' && combatActive) || (activeTab === 'chase' && chaseActive)"
              size="xs"
              variant="danger"
              :disabled="busy"
              data-testid="coc7-end-encounter-btn"
              @click="handleEndCurrent"
            >
              <Square class="h-3 w-3" />
              <span>{{ t('coc7EndEncounterBtn') }}</span>
            </DfButton>
          </template>

          <DfButton
            v-if="hasRecentSummary || (activeTab === 'combat' && showEndedCombat) || (activeTab === 'chase' && showEndedChase)"
            size="xs"
            variant="ghost"
            :aria-label="t('close')"
            data-testid="coc7-dismiss-summary"
            @click="dismissSummary"
          >
            <X class="h-3.5 w-3.5" />
          </DfButton>

          <DfButton
            size="xs"
            variant="ghost"
            :aria-label="collapsed ? t('expand') : t('collapse')"
            @click="collapsed = !collapsed"
          >
            <ChevronDown v-if="collapsed" class="h-3.5 w-3.5" />
            <ChevronUp v-else class="h-3.5 w-3.5" />
          </DfButton>
        </div>
      </header>

      <div v-if="!collapsed" class="p-3.5 max-h-[38vh] overflow-y-auto">
        <Coc7CombatPanel
          v-if="activeTab === 'combat' && combat && showCombatPanel"
          :combat="combat"
          :active-user-id="activeUserId"
          :is-gm="isGm"
          :readonly="readonly"
          :busy="busy"
          @act="runAction"
        />
        <Coc7ChasePanel
          v-else-if="activeTab === 'chase' && chase && showChasePanel"
          :chase="chase"
          :active-user-id="activeUserId"
          :is-gm="isGm"
          :readonly="readonly"
          :busy="busy"
          @act="runAction"
        />
      </div>
    </section>
  </div>

  <Coc7StartCombatModal
    v-model:open="startCombatOpen"
    :players="players"
    :submitting="busy"
    @close="startCombatOpen = false"
    @submit="participants => runAction('combat_start', { participants })"
  />

  <Coc7StartChaseModal
    v-model:open="startChaseOpen"
    :players="players"
    :submitting="busy"
    @close="startChaseOpen = false"
    @submit="payload => runAction('chase_start', payload)"
  />
</template>
