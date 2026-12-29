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
}>(), {
  isGm: false,
  readonly: false,
  refreshVersion: 0,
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
const dismissedEndedId = ref('')
const startCombatOpen = ref(false)
const startChaseOpen = ref(false)

let epoch = 0
let unmounted = false

const combatActive = computed(() => Boolean(combat.value?.active))
const chaseActive = computed(() => Boolean(chase.value?.active))
const hasActiveEncounter = computed(() => combatActive.value || chaseActive.value)

const hasRecentSummary = computed(() => {
  if (hasActiveEncounter.value) return false
  const cId = combat.value?.combat_id ? `c:${combat.value.combat_id}` : ''
  const chId = chase.value?.chase_id ? `ch:${chase.value.chase_id}` : ''
  if (cId && cId !== dismissedEndedId.value && (combat.value?.log?.length || combat.value?.outcome)) return true
  if (chId && chId !== dismissedEndedId.value && (chase.value?.log?.length || chase.value?.outcome)) return true
  return false
})

const showDock = computed(() =>
  hasActiveEncounter.value
  || hasRecentSummary.value
  || (props.isGm && !props.readonly),
)

const tabItems = computed(() => {
  const items: Array<{ id: string; label: string; icon: typeof Swords }> = []
  if (combat.value) items.push({ id: 'combat', label: t('coc7EncounterTabCombat'), icon: Swords })
  if (chase.value) items.push({ id: 'chase', label: t('coc7EncounterTabChase'), icon: Flag })
  return items
})

function syncActiveTab() {
  if (combatActive.value && !chaseActive.value) {
    activeTab.value = 'combat'
  } else if (chaseActive.value && !combatActive.value) {
    activeTab.value = 'chase'
  } else if (activeTab.value === 'combat' && !combat.value && chase.value) {
    activeTab.value = 'chase'
  } else if (activeTab.value === 'chase' && !chase.value && combat.value) {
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
  busy.value = true
  try {
    const res = await coc7Api.encounterAction(props.gameKey, action, payload, props.viewerQuery)
    if (res.coc7) {
      combat.value = res.coc7.combat ?? null
      chase.value = res.coc7.chase ?? null
      dismissedEndedId.value = ''
      syncActiveTab()
    } else {
      await refresh()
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
    toast.error(errorMessage(err))
    await refresh()
  } finally {
    busy.value = false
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
  if (activeTab.value === 'chase' && chase.value?.chase_id) {
    dismissedEndedId.value = `ch:${chase.value.chase_id}`
  } else if (combat.value?.combat_id) {
    dismissedEndedId.value = `c:${combat.value.combat_id}`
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
  () => {
    epoch += 1
    combat.value = null
    chase.value = null
    dismissedEndedId.value = ''
    void refresh()
  },
  { immediate: true },
)

watch(() => props.refreshVersion, (next, prev) => {
  if (next !== prev) void refresh()
})

onBeforeUnmount(() => {
  unmounted = true
  epoch += 1
})
</script>

<template>
  <div v-if="showDock" class="shrink-0 px-4 md:px-6 pt-2" data-testid="coc7-encounter-dock">
    <!-- Idle KP Launcher Strip -->
    <div
      v-if="!hasActiveEncounter && !hasRecentSummary"
      class="mx-auto w-full max-w-[840px] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/80 px-3.5 py-2 pr-16 flex flex-wrap items-center justify-between gap-2"
      data-testid="coc7-encounter-launcher"
    >
      <span class="text-xs font-medium text-[var(--text-secondary)]">
        {{ t('coc7EncounterIdleBar') }}
      </span>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton
          size="xs"
          variant="accent-soft"
          data-testid="coc7-open-start-combat"
          @click="startCombatOpen = true"
        >
          <Swords class="h-3.5 w-3.5" />
          <span>{{ t('coc7StartCombatBtn') }}</span>
        </DfButton>
        <DfButton
          size="xs"
          variant="outline"
          data-testid="coc7-open-start-chase"
          @click="startChaseOpen = true"
        >
          <Flag class="h-3.5 w-3.5" />
          <span>{{ t('coc7StartChaseBtn') }}</span>
        </DfButton>
      </div>
    </div>

    <!-- Active or Recently Ended Encounter Console -->
    <section
      v-else
      class="mx-auto w-full max-w-[840px] rounded-2xl border shadow-sm overflow-hidden"
      :class="highlightActive
        ? 'border-[var(--accent-strong)] bg-[var(--bg-surface-1)]'
        : 'border-[var(--border-default)] bg-[var(--bg-surface-1)]/95'"
    >
      <header class="px-3.5 py-2.5 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0 flex-1">
          <DfBadge :variant="hasActiveEncounter ? (highlightActive ? 'accent' : 'info') : 'neutral'" dot>
            {{ hasActiveEncounter ? t('coc7EncounterLiveBadge') : t('coc7EncounterEndedBadge') }}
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
            v-if="!hasActiveEncounter && hasRecentSummary"
            size="xs"
            variant="ghost"
            :aria-label="t('close')"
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
          v-if="activeTab === 'combat' && combat"
          :combat="combat"
          :active-user-id="activeUserId"
          :is-gm="isGm"
          :readonly="readonly"
          :busy="busy"
          @act="runAction"
        />
        <Coc7ChasePanel
          v-else-if="activeTab === 'chase' && chase"
          :chase="chase"
          :active-user-id="activeUserId"
          :is-gm="isGm"
          :readonly="readonly"
          :busy="busy"
          @act="runAction"
        />
      </div>
    </section>

    <Coc7StartCombatModal
      :open="startCombatOpen"
      :players="players"
      :submitting="busy"
      @update:open="startCombatOpen = $event"
      @close="startCombatOpen = false"
      @submit="participants => runAction('combat_start', { participants })"
    />

    <Coc7StartChaseModal
      :open="startChaseOpen"
      :players="players"
      :submitting="busy"
      @update:open="startChaseOpen = $event"
      @close="startChaseOpen = false"
      @submit="payload => runAction('chase_start', payload)"
    />
  </div>
</template>
