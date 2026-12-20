<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Play, Swords } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { GameplayResponse, JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import CombatActionDock from './CombatActionDock.vue'
import CombatDecisionBanner from './CombatDecisionBanner.vue'
import CombatTreasurePanel from './CombatTreasurePanel.vue'
import ConditionAdjudicator, { type AdjudicableCondition } from './ConditionAdjudicator.vue'
import GridCombatBoard from './GridCombatBoard.vue'
import {
  battleDistance,
  buildBattleTokens,
  UNTURNED_AREA_SHAPES,
} from './battleView'
import { castRangeScope } from './spellPayload'
import { useGridCombat, type PlaceableArea } from './useGridCombat'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatState,
  RulesetPendingDecision,
} from './types'

const props = withDefaults(defineProps<{
  gameKey: string
  actorId: string
  isGm?: boolean
  gameplayRes: GameplayResponse | null
  busy?: boolean
  splitLayout?: boolean
}>(), {
  isGm: false,
  busy: false,
  splitLayout: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
  decide: [decision: RulesetPendingDecision, option: string, extra?: JsonRecord]
}>()

const { t } = useAppLocale()
const dockTab = ref<'attack' | 'spell' | 'move' | 'item' | 'feature'>('attack')
const selectedTargetId = ref('')
const selectedSpellRef = ref('')
const castOriginId = ref('')
const previewAffected = ref<string[]>([])
const treasureTableRef = ref('')
const treasureResult = ref('')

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
const endTurnAction = computed(() => findAction('end_turn'))
const endCombatAction = computed(() => findAction('combat.end'))
const treasureAction = computed(() => findAction('exploration.roll_treasure'))
const treasureTables = computed(() => treasureAction.value?.tables || [])

const actors = computed<RulesetCombatActor[]>(() => (
  Array.isArray(combat.value?.actors) ? combat.value.actors : []
))
const currentActorId = computed(() => String(combat.value?.current_actor_id || ''))
const currentActor = computed(() => actors.value.find(a => a.actor_id === currentActorId.value) || null)

const initiativeActors = computed<RulesetCombatActor[]>(() => {
  const order = Array.isArray(combat.value?.initiative) ? combat.value.initiative : []
  if (!order.length) return actors.value
  const map = new Map(actors.value.map(a => [a.actor_id, a]))
  return order.map(id => map.get(String(id))).filter((x): x is RulesetCombatActor => Boolean(x))
})

const tokens = computed(() => buildBattleTokens(actors.value, currentActorId.value, props.actorId))
const currentToken = computed(() => tokens.value.find(tok => tok.isCurrent) || null)
const originToken = computed(() => (
  castOriginId.value ? tokens.value.find(tok => tok.id === castOriginId.value) || null : null
))
const isOwnTurn = computed(() => (
  props.isGm
  || currentActorId.value === `player:${props.actorId}`
  || currentActorId.value === props.actorId
  || actions.value.some(a => a.type === 'attack' || a.type === 'move' || a.type === 'cast_spell')
))

const selectedSpell = computed(() => (
  spellAction.value?.spells?.find(s => s.spell_ref === selectedSpellRef.value) || null
))

const placeableArea = computed<PlaceableArea | null>(() => {
  const spell = selectedSpell.value
  if (dockTab.value !== 'spell' || !spell || spell.mode !== 'area') return null
  const aim = spell.area_aim ?? 'point'
  const shape = String(spell.shape || '')
  if (aim !== 'angle' && (spell.origin_mode ?? 'center') !== 'center') return null
  if (aim !== 'angle' && !UNTURNED_AREA_SHAPES.has(shape)) return null
  return {
    shape,
    size_ft: Number(spell.size_ft || 0),
    length_ft: Number(spell.length_ft || 0),
    width_ft: Number(spell.width_ft || 0),
    origin_mode: spell.origin_mode,
    area_aim: aim,
    range_scope: castRangeScope(spell, castOriginId.value),
  }
})

const grid = useGridCombat({
  combat,
  moveAction,
  tokens,
  currentToken,
  originToken,
  isOwnTurn,
  placeable: placeableArea,
  selectDockTab: tab => {
    if (tab === 'move') dockTab.value = 'move'
  },
  stage: payload => emit('submit', payload),
  t,
})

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
  <div class="space-y-3" data-testid="dnd2024-combat-stage">
    <!-- Sticky Pending Decision Banners (hit_trigger / hit_reaction_spell / windows) -->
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

    <!-- Round & Economy Bar -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <Swords class="h-4 w-4 text-[var(--accent-strong)]" />
        <strong class="text-[var(--text-primary)]">{{ t('roundLabel', { round: Number(combat?.round || 1) }) }}</strong>
        <span class="px-2 py-0.5 rounded-full text-[11px] font-mono" :class="economy.action ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--bg-surface-1)] text-[var(--text-muted)]'">
          {{ t('combatActionEcon') }} {{ economy.action ? '1' : '0' }}
        </span>
        <span class="px-2 py-0.5 rounded-full text-[11px] font-mono" :class="economy.bonus_action ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--bg-surface-1)] text-[var(--text-muted)]'">
          {{ t('combatBonusEcon') }} {{ economy.bonus_action ? '1' : '0' }}
        </span>
        <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] text-[11px] font-mono text-[var(--accent-strong)]">
          {{ t('combatMoveEcon') }} {{ Number(economy.movement ?? 0) }} {{ t('combatFeetUnit') }}
        </span>
      </div>
      <div class="flex items-center gap-1.5">
        <DfButton v-if="endTurnAction" size="xs" variant="primary" :loading="busy" @click="emit('submit', { type: 'end_turn', actor_id: endTurnAction.actor_id })">
          <Play class="h-3.5 w-3.5" />
          <span>{{ t('combatEndTurn') }}</span>
        </DfButton>
        <DfButton v-if="endCombatAction" size="xs" variant="danger" :loading="busy" @click="emit('submit', { type: 'combat.end' })">
          {{ t('combatEndBattle') }}
        </DfButton>
      </div>
    </div>

    <!-- Main Stage: Board + Controls (responsive split-screen when splitLayout=true) -->
    <div :class="splitLayout ? 'grid grid-cols-1 lg:grid-cols-12 gap-3.5 items-start' : 'space-y-3.5'">
      <div :class="splitLayout ? 'lg:col-span-7 space-y-3' : 'space-y-3'">
        <!-- 2D Authoritative Grid Board -->
        <GridCombatBoard
          v-if="grid.isGrid && grid.board"
          :game-key="gameKey"
          :board="grid.board"
          :tokens="tokens"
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
          @select-token="selectedTargetId = $event"
          @choose-cell="grid.chooseCell($event)"
          @pick-cell="(cell, inter) => grid.chooseOrigin(cell, inter)"
        />

        <!-- Initiative / Combatant Roster Strip -->
        <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
          <button
            v-for="unit in initiativeActors"
            :key="unit.actor_id"
            type="button"
            class="rounded-xl border p-2.5 text-left text-xs transition-all cursor-pointer space-y-1"
            :class="unit.actor_id === currentActorId
              ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]'
              : unit.actor_id === selectedTargetId
                ? 'border-[var(--info)] bg-[var(--bg-surface-1)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)]'"
            @click="selectedTargetId = unit.actor_id"
          >
            <div class="flex items-center justify-between gap-1.5">
              <strong class="truncate text-[var(--text-primary)]">{{ unit.name }}</strong>
              <span v-if="(unit.armor_class ?? unit.ac) !== undefined" class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">
                AC {{ unit.armor_class ?? unit.ac }}
              </span>
            </div>
            <div class="flex items-center justify-between text-[11px] font-mono text-[var(--text-secondary)]">
              <span>HP {{ unit.hp ?? '?' }}/{{ unit.max_hp ?? '?' }}</span>
              <span v-if="!grid.isGrid && unit.position !== undefined">{{ unit.position }} {{ t('combatFeetUnit') }}</span>
            </div>
            <div v-if="unit.max_hp" class="h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
              <div
                class="h-full rounded-full transition-all"
                :class="unit.kind === 'enemy' ? 'bg-[var(--danger)]' : 'bg-[var(--success)]'"
                :style="{ width: `${Math.max(0, Math.min(100, (Number(unit.hp || 0) / Math.max(1, Number(unit.max_hp))) * 100))}%` }"
              />
            </div>
          </button>
        </div>
      </div>

      <div :class="splitLayout ? 'lg:col-span-5 space-y-3' : 'space-y-3'">
        <CombatActionDock
          v-model:tab="dockTab"
          v-model:spell-ref="selectedSpellRef"
          v-model:cast-origin-id="castOriginId"
          :game-key="gameKey"
          :state-version="stateVersion"
          :actions="actions"
          :current-actor="currentActor"
          :tokens="tokens"
          :grid="grid"
          :target-id="selectedTargetId"
          :distance-to-target="distanceToTarget"
          :busy="busy"
          @stage="emit('submit', $event)"
          @update:target-id="selectedTargetId = $event"
          @preview-affected="previewAffected = $event"
        />

        <!-- GM Condition Adjudicator -->
        <ConditionAdjudicator
          v-if="isGm && conditionCatalog.length"
          :conditions="conditionCatalog"
          :targets="adjudicationTargets"
          :busy="busy"
          @submit="emit('submit', { type: 'gm_condition', ...$event })"
        />

        <!-- GM Treasure Roller -->
        <CombatTreasurePanel
          v-if="isGm && treasureTables.length"
          v-model="treasureTableRef"
          :tables="treasureTables"
          :result="treasureResult"
          :busy="busy"
          @roll="rollTreasure"
        />

        <!-- Recent Combat Events -->
        <div v-if="recentEvents.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-1">
          <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            {{ t('combatRecentEvents') }}
          </div>
          <div v-for="(ev, idx) in recentEvents" :key="String(ev.event_id || idx)" class="text-xs text-[var(--text-secondary)] font-mono truncate">
            {{ ev.actor_name ? `${ev.actor_name}: ` : '' }}{{ ev.summary || ev.message || ev.type }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
</style>
