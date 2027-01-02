<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Info, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { GameplayResponse, JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import CombatActionDock from './CombatActionDock.vue'
import CombatAdjudicationsPanel from './CombatAdjudicationsPanel.vue'
import CombatDecisionBanner from './CombatDecisionBanner.vue'
import CombatInitiativeStrip from './CombatInitiativeStrip.vue'
import CombatRecentEvents from './CombatRecentEvents.vue'
import CombatTargetContextCard from './CombatTargetContextCard.vue'
import CombatTheaterArena from './CombatTheaterArena.vue'
import CombatTurnControlPanel from './CombatTurnControlPanel.vue'
import type { AdjudicableCondition } from './ConditionAdjudicator.vue'
import GridCombatBoard from './GridCombatBoard.vue'
import LegendaryActionWindow from './LegendaryActionWindow.vue'
import { battleDistance } from './battleView'
import { castPlaceableArea } from './spellPayload'
import { extractTreasureRollResult } from './treasureResultFormat'
import { useCombatHud } from './useCombatHud'
import { useCombatDockSafeArea } from './useCombatDockSafeArea'
import { useGridCombat, type PlaceableArea } from './useGridCombat'
import { useTurnControl } from './useTurnControl'
import { canControlCurrentTurn, extractTurnControl, filterDockActions, isEnemyTurnActor, resolveIsOwnTurn, withTurnFences } from './turnControlBridge'
import { useTeleportCast } from './useTeleportCast'
import type {
  RulesetAdjudication,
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
const dockTab = ref<'attack' | 'spell' | 'move' | 'item' | 'feature' | 'special' | 'enemy_spellcasting'>('attack')
const enemyPlaceable = ref<PlaceableArea | null>(null)
const capabilityPlaceable = ref<PlaceableArea | null>(null)
const legendaryPlaceable = ref<PlaceableArea | null>(null)
const selectedTargetId = ref('')
const selectedSpellRef = ref('')
const castOriginId = ref('')
const previewAffected = ref<string[]>([])
const treasureTableRef = ref('')
const treasureResult = ref('')
const stageRoot = ref<HTMLElement | null>(null)
const dockWrap = ref<HTMLElement | null>(null)
const mobileIntelOpen = ref(false)
// `--combat-dock-safe-bottom` is the occupied bottom strip (dock height + 12px
// gap); the theater roster padding and fullscreen grid viewport both read it.
useCombatDockSafeArea({ active: () => props.fullscreen, dock: dockWrap, target: stageRoot })

const { controlBusy, effectiveGameplayRes, runControlCommand } = useTurnControl({
  gameKey: () => props.gameKey, gameplayRes: () => props.gameplayRes,
})
const gameplay = computed<JsonRecord>(() => {
  const res = effectiveGameplayRes.value
  return res ? ((res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord) : {}
})
const stateVersion = computed(() => Number(gameplay.value.state_version ?? 0))
const combat = computed<RulesetCombatState | null>(() => {
  const c = gameplay.value.combat || effectiveGameplayRes.value?.combat
  return c && typeof c === 'object' ? (c as RulesetCombatState) : null
})

const actions = computed<RulesetCombatAction[]>(() => {
  const raw = effectiveGameplayRes.value?.available_actions || gameplay.value.available_actions
  return Array.isArray(raw) ? (raw as RulesetCombatAction[]) : []
})
const legendaryActive = computed(() => actions.value.some(a => (
  a.type === 'legendary_action' || a.type === 'legendary_action.skip'
)))

const findAction = (type: string) => dockActions.value.find(r => r.type === type) || null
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
  ownActorId: props.actorId, gameplayRes: () => effectiveGameplayRes.value, t,
})
const currentToken = computed(() => tokens.value.find(tok => tok.isCurrent) || null)
const legendaryOriginId = computed(() => (
  legendaryActive.value ? String(legendaryPlaceable.value?.actor_id || '') : ''
))
const originToken = computed(() => {
  const id = legendaryActive.value ? legendaryOriginId.value : castOriginId.value
  return id ? tokens.value.find(tok => tok.id === id) || null : null
})
const turnControl = computed(() => extractTurnControl(gameplay.value))
const isEnemyTurn = computed(() => isEnemyTurnActor(currentActorId.value, currentActor.value))
const canControlTurn = computed(() => Boolean(props.isGm && canControlCurrentTurn(turnControl.value, currentActorId.value)))
const isOwnTurn = computed(() => resolveIsOwnTurn({
  isGm: props.isGm, actorId: props.actorId, currentActorId: currentActorId.value,
  currentActor: currentActor.value, turnControl: turnControl.value, actions: actions.value,
}))
const dockActions = computed<RulesetCombatAction[]>(() => filterDockActions(actions.value, {
  currentActorId: currentActorId.value, isEnemyTurn: isEnemyTurn.value, canControl: canControlTurn.value,
  turnControlDeclared: turnControl.value !== undefined, turnControl: turnControl.value,
}))
const showTurnControlPanel = computed(() => Boolean(props.isGm && isEnemyTurn.value && turnControl.value))
const stageIntent = (payload: JsonRecord) => emit('submit', withTurnFences(payload, turnControl.value, currentActorId.value))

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
  if (legendaryActive.value) return legendaryPlaceable.value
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
  stage: stageIntent,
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
const adjudications = computed<RulesetAdjudication[]>(() => {
  const raw = gameplay.value.adjudications
  return Array.isArray(raw) ? (raw as unknown as RulesetAdjudication[]) : []
})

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
watch(() => props.gameplayRes, (res) => {
  const rolled = extractTreasureRollResult(res)
  if (rolled) treasureResult.value = rolled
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
        :game-key="gameKey" :rule-id="ruleId" :is-gm="isGm" fullscreen
        :board="grid.board" :zones="combat?.zones"
        :tokens="tokens" :floaters="floaters"
        :movement-remaining="Number(moveAction?.movement_remaining || 0)"
        :target-id="selectedTargetId" :selectable-ids="actors.map(a => a.actor_id)"
        :selected-cell="grid.selectedCell" :reachable="grid.reachable" :can-move="grid.canMove"
        :placement="grid.canPlace || grid.originPoint ? { armed: grid.placementArmed, origin: grid.originPoint, overlay: grid.overlay } : null"
        :preview-affected="previewAffected"
        :range-cells="grid.rangeCells" :range-gates="grid.rangeGates"
        :diagonal="grid.diagonalRule" :teleport-cells="grid.teleportCells"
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
    <div class="pointer-events-none absolute top-[calc(0.75rem+env(safe-area-inset-top))] inset-x-3 sm:inset-x-4 z-20 flex justify-center">
      <div class="pointer-events-auto w-full max-w-5xl">
        <CombatInitiativeStrip
          :round="Number(combat?.round || 1)" :actors="initiativeActors" :current-actor-id="currentActorId"
          :selected-target-id="selectedTargetId" :rule-id="ruleId" fullscreen can-fullscreen show-close
          :can-end-combat="canEndCombat" :busy="busy"
          @select="selectedTargetId = $event" @toggle-fullscreen="emit('toggle-fullscreen')"
          @end-combat="confirmAndEndCombat" @close="emit('close')"
        />
      </div>
    </div>
    <!-- Floating Pending Decisions (only rendered when active) -->
    <div v-if="pendingDecisions.length" class="pointer-events-none absolute top-[calc(76px+env(safe-area-inset-top))] inset-x-3 sm:inset-x-4 z-30 flex justify-center">
      <div class="pointer-events-auto w-full max-w-2xl space-y-2">
        <CombatDecisionBanner
          v-for="(dec, idx) in pendingDecisions" :key="String(dec.decision_id || dec.id || idx)"
          :decision="dec" :actors="actors" :busy="busy" sticky
          @decide="(opt, extra) => emit('decide', dec, opt, extra)"
        />
      </div>
    </div>
    <!-- Legendary action window (GM only; hidden when none) -->
    <div v-if="legendaryActive" class="pointer-events-none absolute top-[calc(76px+env(safe-area-inset-top))] inset-x-3 sm:inset-x-4 z-30 flex justify-center">
      <div class="pointer-events-auto w-full max-w-2xl">
        <LegendaryActionWindow
          :actions="actions" :tokens="tokens" :grid="grid" :is-gm="isGm" :busy="busy"
          @submit="emit('submit', $event)" @placeable-change="legendaryPlaceable = $event"
        />
      </div>
    </div>
    <!-- Mobile (<md) Toggle Pill for Left Target & Event Intel -->
    <div class="md:hidden absolute left-3 top-[calc(82px+env(safe-area-inset-top))] z-20">
      <DfButton
        size="xs"
        :variant="mobileIntelOpen ? 'primary' : 'outline'"
        class="rounded-full shadow-lg !bg-[var(--glass-bg-strong)] backdrop-blur-md"
        :aria-expanded="mobileIntelOpen"
        data-testid="combat-mobile-intel-toggle"
        @click="mobileIntelOpen = !mobileIntelOpen"
      >
        <X v-if="mobileIntelOpen" class="h-3.5 w-3.5" />
        <Info v-else class="h-3.5 w-3.5" />
        <span>{{ t('mobileCombatIntel') }}</span>
      </DfButton>
    </div>
    <!-- Floating Left Target Context & On-Demand GM Tools -->
    <div
      class="pointer-events-none absolute left-3 sm:left-4 z-20 w-[300px] max-w-[calc(100vw-1.5rem)] space-y-2"
      :class="mobileIntelOpen ? 'block top-[calc(120px+env(safe-area-inset-top))] md:top-[calc(82px+env(safe-area-inset-top))]' : 'hidden md:block top-[calc(82px+env(safe-area-inset-top))]'"
    >
      <div class="pointer-events-auto">
        <CombatTargetContextCard
          v-model:treasure-ref="treasureTableRef" :target="selectedTarget" :distance-ft="distanceToTarget"
          :rule-id="ruleId" :is-gm="isGm" :condition-catalog="conditionCatalog" :adjudication-targets="adjudicationTargets"
          :treasure-tables="treasureTables" :treasure-result="treasureResult" :busy="busy"
          @adjudicate-condition="emit('submit', $event)" @roll-treasure="rollTreasure"
        />
      </div>
      <CombatAdjudicationsPanel :adjudications="adjudications" :is-gm="isGm" :busy="busy" @resolve="emit('submit', $event)" />
      <CombatRecentEvents :events="recentEvents" floating />
    </div>
    <!-- Bottom Centered Floating Game Action Dock -->
    <div ref="dockWrap" class="pointer-events-none absolute bottom-[max(0.75rem,env(safe-area-inset-bottom))] inset-x-3 sm:inset-x-4 z-20 flex justify-center">
      <div class="pointer-events-auto w-full max-w-4xl space-y-2">
        <CombatTurnControlPanel
          v-if="showTurnControlPanel"
          :turn-control="turnControl || null" :current-actor-id="currentActorId"
          :current-actor-name="currentActor?.name" :busy="busy || controlBusy"
          @command="runControlCommand"
        />
        <CombatActionDock
          v-model:tab="dockTab" v-model:spell-ref="selectedSpellRef" v-model:cast-origin-id="castOriginId"
          :game-key="gameKey" :rule-id="ruleId" :state-version="stateVersion"
          :turn-control="turnControl || null"
          :actions="dockActions" :current-actor="currentActor" :economy="economy"
          :tokens="tokens" :grid="grid" :teleport="teleport" :scene-objects="sceneObjects"
          :target-id="selectedTargetId" :distance-to-target="distanceToTarget"
          :is-gm="isGm" :busy="busy" fullscreen
          @stage="stageIntent"
          @end-combat="confirmAndEndCombat"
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
    <LegendaryActionWindow
      v-if="legendaryActive"
      :actions="actions" :tokens="tokens" :grid="grid" :is-gm="isGm" :busy="busy"
      @submit="emit('submit', $event)"
      @placeable-change="legendaryPlaceable = $event"
    />
    <!-- Main Visual Battlefield (2D Grid OR Atmospheric Theater Arena) -->
    <GridCombatBoard
      v-if="grid.isGrid && grid.board"
      :game-key="gameKey" :rule-id="ruleId" :is-gm="isGm"
      :board="grid.board" :zones="combat?.zones"
      :tokens="tokens" :floaters="floaters"
      :movement-remaining="Number(moveAction?.movement_remaining || 0)"
      :target-id="selectedTargetId" :selectable-ids="actors.map(a => a.actor_id)"
      :selected-cell="grid.selectedCell" :reachable="grid.reachable" :can-move="grid.canMove"
      :placement="grid.canPlace || grid.originPoint ? { armed: grid.placementArmed, origin: grid.originPoint, overlay: grid.overlay } : null"
      :preview-affected="previewAffected"
      :range-cells="grid.rangeCells" :range-gates="grid.rangeGates"
      :diagonal="grid.diagonalRule" :teleport-cells="grid.teleportCells"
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

    <CombatAdjudicationsPanel
      :adjudications="adjudications"
      :is-gm="isGm"
      :busy="busy"
      @resolve="emit('submit', $event)"
    />

    <!-- Unified Bottom Action Dock -->
    <CombatTurnControlPanel
      v-if="showTurnControlPanel"
      :turn-control="turnControl || null" :current-actor-id="currentActorId"
      :current-actor-name="currentActor?.name" :busy="busy || controlBusy"
      @command="runControlCommand"
    />
    <CombatActionDock
      v-model:tab="dockTab" v-model:spell-ref="selectedSpellRef" v-model:cast-origin-id="castOriginId"
      :game-key="gameKey" :rule-id="ruleId" :state-version="stateVersion"
      :turn-control="turnControl || null"
      :actions="dockActions" :current-actor="currentActor" :economy="economy"
      :tokens="tokens" :grid="grid" :teleport="teleport" :scene-objects="sceneObjects"
      :target-id="selectedTargetId" :distance-to-target="distanceToTarget"
      :is-gm="isGm" :busy="busy"
      @stage="stageIntent"
      @update:target-id="selectedTargetId = $event"
      @preview-affected="previewAffected = $event"
      @enemy-placeable="enemyPlaceable = $event"
      @capability-placeable="capabilityPlaceable = $event"
    />

    <!-- Compact Recent Combat Events -->
    <CombatRecentEvents :events="recentEvents" />
  </div>
</template>
