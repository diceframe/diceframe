<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ScrollText } from 'lucide-vue-next'
import type { GameplayResponse, JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import CombatActionDock from './CombatActionDock.vue'
import CombatDecisionBanner from './CombatDecisionBanner.vue'
import CombatInitiativeStrip from './CombatInitiativeStrip.vue'
import CombatTargetContextCard from './CombatTargetContextCard.vue'
import CombatTheaterArena from './CombatTheaterArena.vue'
import type { AdjudicableCondition } from './ConditionAdjudicator.vue'
import GridCombatBoard from './GridCombatBoard.vue'
import { battleDistance } from './battleView'
import { formatCombatEventSummary } from './combatSupport'
import { castPlaceableArea } from './spellPayload'
import { useCombatHud } from './useCombatHud'
import { useCombatDockSafeArea } from './useCombatDockSafeArea'
import { useGridCombat, type PlaceableArea } from './useGridCombat'
import { useTeleportCast } from './useTeleportCast'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatState,
  RulesetPendingDecision,
  RulesetSceneObject,
} from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  gameKey: string
  ruleId?: string
  actorId: string
  isGm?: boolean
  gameplayRes: GameplayResponse | null
  busy?: boolean
  splitLayout?: boolean
  fullscreen?: boolean
  canFullscreen?: boolean
  showClose?: boolean
}>(), {
  ruleId: '',
  isGm: false,
  busy: false,
  splitLayout: false,
  fullscreen: false,
  canFullscreen: false,
  showClose: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
  decide: [decision: RulesetPendingDecision, option: string, extra?: JsonRecord]
  'toggle-fullscreen': []
  close: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const dockTab = ref<'attack' | 'spell' | 'move' | 'item' | 'feature' | 'enemy_spellcasting'>('attack')
const enemyPlaceable = ref<PlaceableArea | null>(null)
const capabilityPlaceable = ref<PlaceableArea | null>(null)
const selectedTargetId = ref('')
const selectedSpellRef = ref('')
const castOriginId = ref('')
const previewAffected = ref<string[]>([])
const treasureTableRef = ref('')
const treasureResult = ref('')
const eventsExpanded = ref(false)
const stageRoot = ref<HTMLElement | null>(null)
const dockWrap = ref<HTMLElement | null>(null)
// `--combat-dock-safe-bottom` is the occupied bottom strip (dock height + 12px
// gap); the theater roster padding and fullscreen grid viewport both read it.
useCombatDockSafeArea({ active: () => props.fullscreen, dock: dockWrap, target: stageRoot })

const gameplay = computed<JsonRecord>(() => {
  const res = props.gameplayRes
  if (!res) return {}
  return ((res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord)
})

const stateVersion = computed(() => Number(gameplay.value.state_version ?? 0))
const combat = computed<RulesetCombatState | null>(() => {
  const c = gameplay.value.combat || props.gameplayRes?.combat
  return c && typeof c === 'object' ? (c as RulesetCombatState) : null
})

const actions = computed<RulesetCombatAction[]>(() => {
  const raw = props.gameplayRes?.available_actions || gameplay.value.available_actions
  return Array.isArray(raw) ? (raw as RulesetCombatAction[]) : []
})

const findAction = (type: string) => actions.value.find(r => r.type === type) || null
const moveAction = computed(() => findAction('move'))
const spellAction = computed(() => findAction('cast_spell'))
const endCombatAction = computed(() => findAction('combat.end'))
const canEndCombat = computed(() => Boolean(endCombatAction.value || props.isGm))
const treasureAction = computed(() => findAction('exploration.roll_treasure'))
const treasureTables = computed(() => treasureAction.value?.tables || [])

const actors = computed<RulesetCombatActor[]>(() => (
  Array.isArray(combat.value?.actors) ? combat.value.actors : []
))
const sceneObjects = computed<RulesetSceneObject[]>(() => (
  Array.isArray(combat.value?.scene_objects) ? combat.value.scene_objects : []
))
const currentActorId = computed(() => String(combat.value?.current_actor_id || ''))
const currentActor = computed(() => actors.value.find(a => a.actor_id === currentActorId.value) || null)
const selectedTarget = computed(() => actors.value.find(a => a.actor_id === selectedTargetId.value) || null)

const initiativeActors = computed<RulesetCombatActor[]>(() => {
  const order = Array.isArray(combat.value?.initiative) ? combat.value.initiative : []
  if (!order.length) return actors.value
  const map = new Map(actors.value.map(a => [a.actor_id, a]))
  return order.map(id => map.get(String(id))).filter((x): x is RulesetCombatActor => Boolean(x))
})

const { tokens, floaters, portraitForActor } = useCombatHud({
  gameKey: () => props.gameKey, actors: () => actors.value, currentActorId: () => currentActorId.value,
  ownActorId: props.actorId, gameplayRes: () => props.gameplayRes, t,
})
const currentToken = computed(() => tokens.value.find(tok => tok.isCurrent) || null)
const originToken = computed(() => (
  castOriginId.value ? tokens.value.find(tok => tok.id === castOriginId.value) || null : null
))
const isOwnTurn = computed(() => (
  props.isGm
  || currentActorId.value === `player:${props.actorId}`
  || currentActorId.value === props.actorId
  || actions.value.some(a => a.type === 'attack' || a.type === 'familiar_attack' || a.type === 'move' || a.type === 'cast_spell')
))

const selectedSpell = computed(() => (
  spellAction.value?.spells?.find(s => s.spell_ref === selectedSpellRef.value) || null
))
const teleportSpell = computed(() => (dockTab.value === 'spell' ? selectedSpell.value : null))
const teleport = useTeleportCast({
  spell: teleportSpell,
  originActorId: castOriginId,
  grid: computed(() => Boolean(combat.value?.board && combat.value?.position_mode === 'grid')),
  rangeBase: computed(() => Number(selectedSpell.value?.range_base ?? selectedSpell.value?.range ?? 0)),
})

const placeableArea = computed<PlaceableArea | null>(() => {
  if (dockTab.value === 'enemy_spellcasting') return enemyPlaceable.value
  if (dockTab.value === 'feature') return capabilityPlaceable.value
  return dockTab.value === 'spell' ? castPlaceableArea(selectedSpell.value, castOriginId.value) : null
})

const grid = useGridCombat({
  combat,
  moveAction,
  tokens,
  currentToken,
  originToken,
  isOwnTurn,
  placeable: placeableArea,
  teleport,
  selectDockTab: tab => {
    if (tab === 'move') dockTab.value = 'move'
  },
  stage: payload => emit('submit', payload),
  t,
})
watch(selectedSpellRef, () => { grid.clearPlacement(); castOriginId.value = ''; teleport.reset() })
// Tab changes drop stale placement/origin/aim so values cannot carry over.
watch(dockTab, mode => { grid.clearPlacement(); castOriginId.value = ''; teleport.reset(); if (mode !== 'enemy_spellcasting') enemyPlaceable.value = null; if (mode !== 'feature') capabilityPlaceable.value = null })
watch([() => Boolean(selectedSpell.value), () => grid.isGrid], () => teleport.reset())
watch(castOriginId, () => { grid.clearPlacement(); teleport.clearCell() })

const pendingDecisions = computed<RulesetPendingDecision[]>(() => {
  const fromAction = findAction('decision.resolve')?.decisions
  if (Array.isArray(fromAction) && fromAction.length) return fromAction
  const list = combat.value?.pending_decisions || gameplay.value.pending_decisions || props.gameplayRes?.pending_decisions
  return Array.isArray(list) ? (list as RulesetPendingDecision[]) : []
})

const conditionCatalog = computed<AdjudicableCondition[]>(() => (
  Array.isArray(combat.value?.condition_catalog) ? combat.value.condition_catalog : []
))
const adjudicationTargets = computed(() => actors.value.map(a => ({ id: a.actor_id, name: a.name })))

const recentEvents = computed<JsonRecord[]>(() => {
  const list = gameplay.value.recent_combat_events
  return Array.isArray(list) ? (list as JsonRecord[]).slice(-8).reverse() : []
})

const economy = computed(() => combat.value?.economy || {})

const distanceToTarget = computed(() => {
  const from = currentToken.value?.coord
  const to = tokens.value.find(tok => tok.id === selectedTargetId.value)?.coord
  if (!from || !to) return 0
  return battleDistance(from, to, grid.cellSize)
})

watch(actors, list => {
  if (!list.some(a => a.actor_id === selectedTargetId.value)) {
    const firstEnemy = list.find(a => a.actor_id !== currentActorId.value && !a.is_dead)
    selectedTargetId.value = firstEnemy?.actor_id || list[0]?.actor_id || ''
  }
}, { immediate: true })

watch(treasureTables, list => {
  if (!list.some(tb => tb.table_ref === treasureTableRef.value)) {
    treasureTableRef.value = list[0]?.table_ref || ''
  }
}, { immediate: true })

async function confirmAndEndCombat(): Promise<void> {
  if (props.busy) return
  const ok = await toast.confirm({
    title: t('combatEndBattle'),
    content: t('combatEndBattle'),
    confirmText: t('confirm'),
    danger: true,
  })
  if (!ok) return
  emit('submit', { type: 'combat.end' })
}

function rollTreasure(): void {
  if (!treasureAction.value || !treasureTableRef.value) return
  emit('submit', {
    type: 'exploration.roll_treasure',
    actor_id: String(treasureAction.value.actor_id || ''),
    table_ref: treasureTableRef.value,
  })
}
</script>

<template>
  <!-- EDGE-TO-EDGE FULLSCREEN IMMERSIVE GAME HUD -->
  <div
    v-if="fullscreen"
    ref="stageRoot"
    class="fixed inset-0 z-[var(--z-overlay)] bg-[#070b13] overflow-hidden select-none"
    data-testid="dnd2024-combat-stage"
    data-fullscreen="true"
  >
    <!-- Full-Viewport Battle Canvas (Grid or Theater) -->
    <div class="absolute inset-0">
      <GridCombatBoard
        v-if="grid.isGrid && grid.board"
        :game-key="gameKey"
        :rule-id="ruleId" :is-gm="isGm"
        fullscreen
        :board="grid.board"
        :zones="combat?.zones"
        :tokens="tokens" :floaters="floaters"
        :movement-remaining="Number(moveAction?.movement_remaining || 0)"
        :target-id="selectedTargetId"
        :selectable-ids="actors.map(a => a.actor_id)"
        :selected-cell="grid.selectedCell"
        :reachable="grid.reachable"
        :can-move="grid.canMove"
        :placement="grid.canPlace || grid.originPoint ? { armed: grid.placementArmed, origin: grid.originPoint, overlay: grid.overlay } : null"
        :preview-affected="previewAffected"
        :range-cells="grid.rangeCells"
        :range-gates="grid.rangeGates"
        :diagonal="grid.diagonalRule"
        :teleport-cells="grid.teleportCells"
        @select-token="selectedTargetId = $event"
        @choose-cell="grid.chooseCell($event)"
        @pick-cell="(cell, inter) => grid.chooseOrigin(cell, inter)"
      />
      <CombatTheaterArena
        v-else
        :actors="initiativeActors"
        :current-actor-id="currentActorId"
        :selected-target-id="selectedTargetId"
        :rule-id="ruleId" :floaters="floaters" :portrait-for="portraitForActor"
        fullscreen
        @select="selectedTargetId = $event"
      />
    </div>
    <!-- Top Centered Floating Initiative Strip -->
    <div class="pointer-events-none absolute top-3 inset-x-4 z-20 flex justify-center">
      <div class="pointer-events-auto w-full max-w-5xl">
        <CombatInitiativeStrip
          :round="Number(combat?.round || 1)"
          :actors="initiativeActors"
          :current-actor-id="currentActorId"
          :selected-target-id="selectedTargetId"
          :rule-id="ruleId"
          fullscreen
          can-fullscreen
          show-close
          :can-end-combat="canEndCombat"
          :busy="busy"
          @select="selectedTargetId = $event"
          @toggle-fullscreen="emit('toggle-fullscreen')"
          @end-combat="confirmAndEndCombat"
          @close="emit('close')"
        />
      </div>
    </div>
    <!-- Floating Pending Decisions (only rendered when active) -->
    <div
      v-if="pendingDecisions.length"
      class="pointer-events-none absolute top-[76px] inset-x-4 z-30 flex justify-center"
    >
      <div class="pointer-events-auto w-full max-w-2xl space-y-2">
        <CombatDecisionBanner
          v-for="(dec, idx) in pendingDecisions"
          :key="String(dec.decision_id || dec.id || idx)"
          :decision="dec"
          :actors="actors"
          :busy="busy"
          sticky
          @decide="(opt, extra) => emit('decide', dec, opt, extra)"
        />
      </div>
    </div>
    <!-- Floating Left Target Context & On-Demand GM Tools -->
    <div class="pointer-events-none absolute left-4 top-[82px] z-20 w-[300px] max-w-[85vw] space-y-2">
      <div class="pointer-events-auto">
        <CombatTargetContextCard
          v-model:treasure-ref="treasureTableRef"
          :target="selectedTarget"
          :distance-ft="distanceToTarget"
          :rule-id="ruleId"
          :is-gm="isGm"
          :condition-catalog="conditionCatalog"
          :adjudication-targets="adjudicationTargets"
          :treasure-tables="treasureTables"
          :treasure-result="treasureResult"
          :busy="busy"
          @adjudicate-condition="emit('submit', $event)"
          @roll-treasure="rollTreasure"
        />
      </div>
      <div v-if="recentEvents.length" class="pointer-events-auto">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          @click="eventsExpanded = !eventsExpanded"
        >
          <ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('combatRecentEvents') }} ({{ recentEvents.length }})</span>
        </button>
        <div
          v-if="eventsExpanded"
          class="mt-1.5 rounded-xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl p-2.5 space-y-1 max-h-44 overflow-y-auto"
        >
          <div v-for="(ev, idx) in recentEvents" :key="String(ev.event_id || idx)" class="text-[11px] text-[var(--text-secondary)]">
            {{ ev.actor_name ? `${ev.actor_name} · ` : '' }}{{ formatCombatEventSummary(ev, t) }}
          </div>
        </div>
      </div>
    </div>
    <!-- Bottom Centered Floating Game Action Dock -->
    <div ref="dockWrap" class="pointer-events-none absolute bottom-3 inset-x-4 z-20 flex justify-center">
      <div class="pointer-events-auto w-full max-w-4xl">
        <CombatActionDock
          v-model:tab="dockTab"
          v-model:spell-ref="selectedSpellRef"
          v-model:cast-origin-id="castOriginId"
          :game-key="gameKey"
          :rule-id="ruleId"
          :state-version="stateVersion"
          :actions="actions"
          :current-actor="currentActor"
          :economy="economy"
          :tokens="tokens"
          :grid="grid"
          :teleport="teleport"
          :scene-objects="sceneObjects"
          :target-id="selectedTargetId"
          :distance-to-target="distanceToTarget"
          :is-gm="isGm"
          :busy="busy"
          fullscreen
          @stage="emit('submit', $event)"
          @update:target-id="selectedTargetId = $event"
          @preview-affected="previewAffected = $event"
          @enemy-placeable="enemyPlaceable = $event"
          @capability-placeable="capabilityPlaceable = $event"
        />
      </div>
    </div>
  </div>
  <!-- SPLIT-SCREEN OR DRAWER GAME HUD -->
  <div v-else class="space-y-3" data-testid="dnd2024-combat-stage">
    <!-- Top Initiative Strip with Fullscreen Trigger -->
    <CombatInitiativeStrip
      :round="Number(combat?.round || 1)"
      :actors="initiativeActors"
      :current-actor-id="currentActorId"
      :selected-target-id="selectedTargetId"
      :rule-id="ruleId"
      :can-fullscreen="canFullscreen"
      :show-close="showClose"
      :can-end-combat="canEndCombat"
      :busy="busy"
      @select="selectedTargetId = $event"
      @toggle-fullscreen="emit('toggle-fullscreen')"
      @end-combat="confirmAndEndCombat"
      @close="emit('close')"
    />
    <!-- Pending Decision Banners -->
    <div v-if="pendingDecisions.length" class="space-y-2">
      <CombatDecisionBanner
        v-for="(dec, idx) in pendingDecisions"
        :key="String(dec.decision_id || dec.id || idx)"
        :decision="dec"
        :actors="actors"
        :busy="busy"
        sticky
        @decide="(opt, extra) => emit('decide', dec, opt, extra)"
      />
    </div>
    <!-- Main Visual Battlefield (2D Grid OR Atmospheric Theater Arena) -->
    <GridCombatBoard
      v-if="grid.isGrid && grid.board"
      :game-key="gameKey"
      :rule-id="ruleId" :is-gm="isGm"
      :board="grid.board"
      :zones="combat?.zones"
      :tokens="tokens" :floaters="floaters"
      :movement-remaining="Number(moveAction?.movement_remaining || 0)"
      :target-id="selectedTargetId"
      :selectable-ids="actors.map(a => a.actor_id)"
      :selected-cell="grid.selectedCell"
      :reachable="grid.reachable"
      :can-move="grid.canMove"
      :placement="grid.canPlace || grid.originPoint ? { armed: grid.placementArmed, origin: grid.originPoint, overlay: grid.overlay } : null"
      :preview-affected="previewAffected"
      :range-cells="grid.rangeCells"
      :range-gates="grid.rangeGates"
      :diagonal="grid.diagonalRule"
      :teleport-cells="grid.teleportCells"
      @select-token="selectedTargetId = $event"
      @choose-cell="grid.chooseCell($event)"
      @pick-cell="(cell, inter) => grid.chooseOrigin(cell, inter)"
    />
    <CombatTheaterArena
      v-else
      :actors="initiativeActors"
      :current-actor-id="currentActorId"
      :selected-target-id="selectedTargetId"
      :rule-id="ruleId" :floaters="floaters" :portrait-for="portraitForActor"
      @select="selectedTargetId = $event"
    />

    <!-- Compact Target Context Card + On-Demand GM Adjudicator -->
    <CombatTargetContextCard
      v-model:treasure-ref="treasureTableRef"
      :target="selectedTarget"
      :distance-ft="distanceToTarget"
      :rule-id="ruleId"
      :is-gm="isGm"
      :condition-catalog="conditionCatalog"
      :adjudication-targets="adjudicationTargets"
      :treasure-tables="treasureTables"
      :treasure-result="treasureResult"
      :busy="busy"
      @adjudicate-condition="emit('submit', $event)"
      @roll-treasure="rollTreasure"
    />

    <!-- Unified Bottom Action Dock -->
    <CombatActionDock
      v-model:tab="dockTab"
      v-model:spell-ref="selectedSpellRef"
      v-model:cast-origin-id="castOriginId"
      :game-key="gameKey"
      :rule-id="ruleId"
      :state-version="stateVersion"
      :actions="actions"
      :current-actor="currentActor"
      :economy="economy"
      :tokens="tokens"
      :grid="grid"
      :teleport="teleport"
      :scene-objects="sceneObjects"
      :target-id="selectedTargetId"
      :distance-to-target="distanceToTarget"
      :is-gm="isGm"
      :busy="busy"
      @stage="emit('submit', $event)"
      @update:target-id="selectedTargetId = $event"
      @preview-affected="previewAffected = $event"
      @enemy-placeable="enemyPlaceable = $event"
      @capability-placeable="capabilityPlaceable = $event"
    />

    <!-- Compact Recent Combat Events -->
    <div v-if="recentEvents.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-1">
      <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
        {{ t('combatRecentEvents') }}
      </div>
      <div v-for="(ev, idx) in recentEvents" :key="String(ev.event_id || idx)" class="text-xs text-[var(--text-secondary)] truncate">
        {{ ev.actor_name ? `${ev.actor_name} · ` : '' }}{{ formatCombatEventSummary(ev, t) }}
      </div>
    </div>
  </div>
</template>
