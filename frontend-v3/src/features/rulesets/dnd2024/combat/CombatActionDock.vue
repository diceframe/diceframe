<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Backpack, Diamond, Footprints, Play, Shield, Sparkles, Square, Swords, Triangle, Wand2, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import CombatAttackPane from './CombatAttackPane.vue'
import CombatCapabilityPane from './CombatCapabilityPane.vue'
import CombatMoveDock from './CombatMoveDock.vue'
import CombatSpellPane from './CombatSpellPane.vue'
import CombatItemPanel from './CombatItemPanel.vue'
import CombatSpecialActionsPane from './CombatSpecialActionsPane.vue'
import EnemySpellcastingPane from './EnemySpellcastingPane.vue'
import type { BattleToken } from './battleView'
import { lightRowsForTab } from './combatSupport'
import type { TeleportCast } from './useTeleportCast'
import type { GridCombat, PlaceableArea } from './useGridCombat'
import type { RulesetCombatAction, RulesetCombatActor, RulesetSceneObject } from '@/features/rulesets/contracts/playContract'
import { canControlCurrentTurn, type TurnControlProjection } from './turnControlBridge'

const props = defineProps<{
  gameKey: string
  ruleId?: string
  stateVersion: number
  actions: RulesetCombatAction[]
  currentActor: RulesetCombatActor | null
  economy?: { action?: boolean; bonus_action?: boolean; reaction?: boolean; movement?: number }
  tokens: BattleToken[]
  grid: GridCombat
  teleport?: TeleportCast
  sceneObjects?: RulesetSceneObject[]
  targetId: string
  distanceToTarget: number
  isGm?: boolean
  busy?: boolean
  fullscreen?: boolean
  turnControl?: TurnControlProjection | null
}>()

const activeTab = defineModel<'attack' | 'spell' | 'move' | 'item' | 'feature' | 'special' | 'enemy_spellcasting'>('tab', { required: true })
const spellRef = defineModel<string>('spellRef', { required: true })
const castOriginId = defineModel<string>('castOriginId', { required: true })

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'end-combat': []
  'update:targetId': [id: string]
  'preview-affected': [ids: string[]]
  'enemy-placeable': [value: PlaceableArea | null]
  'capability-placeable': [value: PlaceableArea | null]
}>()

const { t } = useAppLocale()
const moveDistance = ref(15)
// C03: a managed turn starts Multiattack as a pausable step sequence.
const managedSequence = computed(() => Boolean(
  props.turnControl && props.currentActor
  && canControlCurrentTurn(props.turnControl, props.currentActor.actor_id),
))

const findAction = (type: string) => props.actions.find(r => r.type === type) || null
const attackAction = computed(() => findAction('attack'))
const familiarAttackAction = computed(() => findAction('familiar_attack'))
const attackPaneTargets = computed<RulesetCombatActor[]>(() => (
  attackAction.value?.targets?.length
    ? attackAction.value.targets
    : (familiarAttackAction.value?.targets || [])
))
const familiarPaneTargets = computed<RulesetCombatActor[]>(() => (
  familiarAttackAction.value?.targets?.length
    ? familiarAttackAction.value.targets
    : (attackAction.value?.targets || [])
))
const spellAction = computed(() => findAction('cast_spell'))
const enemyCastingAction = computed(() => findAction('spellcasting'))
const moveAction = computed(() => findAction('move'))
const itemAction = computed(() => findAction('activate_item'))
const cleaveAction = computed(() => findAction('cleave'))
const endTurnAction = computed(() => findAction('end_turn'))
const endCombatAction = computed(() => findAction('combat.end'))
const canEndCombat = computed(() => Boolean(endCombatAction.value || props.isGm))
const lightActions = computed(() => props.actions.filter(r => r.type === 'light_attack'))
const actionLightRows = computed(() => [
  ...lightRowsForTab(lightActions.value, 'action'),
  ...lightRowsForTab(lightActions.value, 'bonus'),
])

const SIMPLE_ACTION_TYPES = new Set(['dash', 'dodge', 'disengage', 'hide', 'death_save', 'stand_up'])
const SPECIAL_ACTION_TYPES = new Set(['escape', 'detach', 'swallow_escape', 'swallow', 'stabilize', 'land_aid', 'multiattack', 'save_action', 'form.change'])

const simpleActions = computed(() => (
  props.actions
    .filter(row => SIMPLE_ACTION_TYPES.has(String(row.type || '')))
    .map((row, idx) => ({
      key: `${row.type}:${String(row.action_id || row.cost || idx)}`,
      type: String(row.type),
      row,
    }))
))
const specialActions = computed(() => props.actions.filter(row => SPECIAL_ACTION_TYPES.has(String(row.type || ''))))

// Entering/leaving enemy spellcasting or the feature tab drops stale preview ids.
watch(activeTab, (tab, prev) => {
  if (tab === 'enemy_spellcasting' || prev === 'enemy_spellcasting') emit('preview-affected', [])
  if (tab !== 'feature') emit('preview-affected', [])
})

const capabilityActions = computed(() => props.actions.filter(r => (
  r.type === 'class_capability' || r.type === 'capability'
)))
const hasCapabilityForm = computed(() => capabilityActions.value.some(r => (
  r.payload?.kind === 'form' || r.requires_active_form === true
)))

function stageMove(): void {
  if (!moveAction.value) return
  if (props.grid.isGrid) {
    props.grid.stageMove()
    return
  }
  if (!moveDistance.value) return
  emit('stage', {
    type: 'move',
    actor_id: moveAction.value.actor_id,
    distance: Number(moveDistance.value),
  })
}

function simpleLabel(row: RulesetCombatAction): string {
  const type = String(row.type || '')
  let base = type
  if (type === 'dash') base = t('combatDash')
  else if (type === 'dodge') base = t('combatDodge')
  else if (type === 'disengage') base = t('combatDisengage')
  else if (type === 'hide') base = t('combatHide')
  else if (type === 'death_save') base = t('combatDeathSave')
  else if (type === 'stand_up') {
    const ft = Number(row.movement_cost || 0)
    base = ft > 0 ? `${t('combatStandUp')} (${ft} ${t('combatFeetUnit')})` : t('combatStandUp')
  }
  return row.cost === 'bonus_action' ? `${base} · ${t('combatBonusEcon')}` : base
}

function stageSimpleAction(row: RulesetCombatAction): void {
  if (row.available === false) return
  emit('stage', {
    type: row.type,
    actor_id: row.actor_id,
    ...(row.action_id ? { action_id: row.action_id } : {}),
  })
}

const tabs = computed(() => [
  { id: 'attack' as const, label: t('combatWeaponLabel'), icon: Swords, show: Boolean(attackAction.value || familiarAttackAction.value || actionLightRows.value.length || cleaveAction.value) },
  { id: 'spell' as const, label: t('combatSpellLabel'), icon: Wand2, show: Boolean(spellAction.value) },
  // Server projects `spellcasting` only for the acting enemy when the viewer may use it.
  { id: 'enemy_spellcasting' as const, label: t('combatEnemySpellcastingLabel'), icon: Wand2, show: Boolean(enemyCastingAction.value) },
  { id: 'move' as const, label: t('combatMoveBtn'), icon: Footprints, show: Boolean(moveAction.value) },
  { id: 'item' as const, label: t('combatItemTab'), icon: Backpack, show: Boolean(itemAction.value?.items?.length) },
  { id: 'feature' as const, label: t('combatCapabilityLabel'), icon: Sparkles, show: Boolean(capabilityActions.value.length || hasCapabilityForm.value) },
  { id: 'special' as const, label: t('combatSpecialActionsTab'), icon: Shield, show: Boolean(specialActions.value.length) },
].filter(tab => tab.show))

watch(tabs, visible => {
  if (visible.length && !visible.some(tab => tab.id === activeTab.value)) {
    activeTab.value = visible[0]!.id
  }
}, { immediate: true })
const hasAnyControl = computed(() => Boolean(tabs.value.length || simpleActions.value.length))
const activeTabVisible = computed(() => tabs.value.some(tab => tab.id === activeTab.value))
const showHeaderBar = computed(() => Boolean(props.currentActor || endTurnAction.value || canEndCombat.value || props.economy))
</script>

<template>
  <div
    class="rounded-2xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl p-3 space-y-2.5 shadow-[0_16px_42px_rgba(0,0,0,0.42)]"
    :class="fullscreen ? 'max-h-[42dvh] overflow-y-auto' : ''"
    data-testid="combat-action-dock"
  >
    <!-- Unified Game HUD Actor + Action Economy + Turn Controls Strip -->
    <div v-if="showHeaderBar" class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]">
      <div class="flex flex-wrap items-center gap-2.5 min-w-0">
        <div v-if="currentActor" class="flex items-center gap-2 min-w-0">
          <PortraitImage
            :rule-id="ruleId"
            :seed="currentActor.actor_id || currentActor.name"
            :name="currentActor.name"
            :size="30"
            class="ring-1 ring-[var(--accent-strong)] shrink-0"
          />
          <div class="min-w-0 leading-tight">
            <div class="text-xs font-bold text-[var(--text-primary)] truncate max-w-[140px]">{{ currentActor.name }}</div>
            <div class="text-[10.5px] font-mono text-[var(--text-muted)]">
              HP {{ currentActor.hp ?? '?' }}/{{ currentActor.max_hp ?? '?' }}
            </div>
          </div>
        </div>

        <div v-if="economy" class="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
          <span
            class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border"
            :class="economy.action
              ? 'border-amber-400/50 bg-amber-500/15 text-amber-300'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)] opacity-60'"
          >
            <Diamond class="h-3 w-3 fill-current" />
            <span>{{ t('combatActionEcon') }} {{ economy.action ? '1' : '0' }}</span>
          </span>
          <span
            class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border"
            :class="economy.bonus_action
              ? 'border-emerald-400/50 bg-emerald-500/15 text-emerald-300'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)] opacity-60'"
          >
            <Triangle class="h-3 w-3 fill-current" />
            <span>{{ t('combatBonusEcon') }} {{ economy.bonus_action ? '1' : '0' }}</span>
          </span>
          <span
            v-if="economy.reaction !== undefined"
            class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border"
            :class="economy.reaction
              ? 'border-violet-400/50 bg-violet-500/15 text-violet-300'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)] opacity-60'"
          >
            <Zap class="h-3 w-3 fill-current" />
            <span>{{ t('combatReactionEcon') }} {{ economy.reaction ? '1' : '0' }}</span>
          </span>
          <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]">
            <Footprints class="h-3 w-3" />
            <span>{{ Number(economy.movement ?? 0) }} {{ t('combatFeetUnit') }}</span>
          </span>
        </div>
      </div>

      <div class="flex items-center gap-1.5 shrink-0">
        <DfButton
          v-if="endTurnAction"
          size="xs"
          variant="primary"
          :loading="busy"
          @click="emit('stage', { type: 'end_turn', actor_id: endTurnAction.actor_id })"
        >
          <Play class="h-3.5 w-3.5" />
          <span>{{ t('combatEndTurn') }}</span>
        </DfButton>
        <DfButton
          v-if="canEndCombat"
          size="xs"
          variant="danger"
          :loading="busy"
          data-testid="combat-dock-end-battle"
          @click="emit('end-combat')"
        >
          <Square class="h-3 w-3" />
          <span>{{ t('combatEndBattle') }}</span>
        </DfButton>
      </div>
    </div>

    <!-- Tab Bar + Quick Simple Actions (hidden completely when no actions are currently available) -->
    <div v-if="hasAnyControl" class="flex flex-wrap items-center justify-between gap-2">
      <div v-if="tabs.length" class="flex flex-wrap gap-1.5">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          class="inline-flex items-center gap-1.5 h-8 px-3 rounded-xl text-xs font-semibold cursor-pointer transition-all"
          :class="activeTab === tab.id
            ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)] shadow-sm'
            : 'border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/90 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)] hover:text-[var(--text-primary)]'"
          @click="activeTab = tab.id"
        >
          <component :is="tab.icon" class="h-3.5 w-3.5" />
          <span>{{ tab.label }}</span>
        </button>
      </div>

      <div v-if="simpleActions.length" class="flex flex-wrap gap-1.5">
        <DfButton
          v-for="item in simpleActions"
          :key="item.key"
          size="xs"
          variant="outline"
          :disabled="busy || item.row.available === false"
          :title="item.row.unavailable_reason ? String(item.row.unavailable_reason) : undefined"
          :loading="busy"
          :data-testid="`combat-simple-${item.type}${item.row.cost === 'bonus_action' ? '-bonus' : ''}`"
          @click="stageSimpleAction(item.row)"
        >
          <Shield class="h-3 w-3" />
          <span>{{ simpleLabel(item.row) }}</span>
        </DfButton>
      </div>
    </div>

    <div
      v-else
      class="py-1.5 px-2 text-xs text-[var(--text-muted)] text-center"
      data-testid="combat-dock-waiting"
    >
      {{ t('combatDockAwaitingWindow') }}
    </div>

    <!-- Active Dock Pane -->
    <CombatAttackPane
      v-if="activeTabVisible && activeTab === 'attack'"
      :attack-action="attackAction"
      :familiar-action="familiarAttackAction"
      :light-actions="actionLightRows"
      :cleave-action="cleaveAction"
      :target-id="targetId"
      :targets="attackPaneTargets"
      :familiar-targets="familiarPaneTargets"
      :distance-to-target="distanceToTarget"
      :busy="busy"
      @stage="emit('stage', $event)"
      @update:target-id="emit('update:targetId', $event)"
    />

    <CombatSpellPane
      v-else-if="activeTab === 'spell'"
      v-model:spell-ref="spellRef"
      v-model:cast-origin-id="castOriginId"
      :game-key="gameKey"
      :state-version="stateVersion"
      :spell-action="spellAction"
      :current-actor="currentActor"
      :tokens="tokens"
      :grid="grid"
      :teleport="teleport"
      :scene-objects="sceneObjects || []"
      :busy="busy"
      @stage="emit('stage', $event)"
      @preview-affected="emit('preview-affected', $event)"
    />

    <EnemySpellcastingPane
      v-else-if="activeTab === 'enemy_spellcasting' && enemyCastingAction"
      :action="enemyCastingAction"
      :current-actor="currentActor"
      :tokens="tokens"
      :grid="grid"
      :busy="busy"
      @stage="emit('stage', $event)"
      @placeable-change="emit('enemy-placeable', $event)"
    />

    <CombatMoveDock
      v-else-if="activeTab === 'move' && moveAction"
      v-model:distance="moveDistance"
      :grid="grid"
      :remaining="Number(moveAction.movement_remaining || 0)"
      :can-stage="grid.isGrid ? Boolean(grid.selectedCell) : Boolean(moveDistance)"
      :busy="busy"
      @stage="stageMove"
    />

    <CombatItemPanel
      v-else-if="activeTab === 'item' && itemAction"
      :action="itemAction"
      :grid-mode="grid.isGrid"
      :busy="busy"
      @stage="emit('stage', $event)"
    />

    <!-- Class Features & Capabilities (Wild Shape, Pact Weapon, breath, etc.) -->
    <CombatCapabilityPane
      v-else-if="activeTab === 'feature' && capabilityActions.length"
      :game-key="gameKey"
      :state-version="stateVersion"
      :actions="capabilityActions"
      :current-actor="currentActor"
      :tokens="tokens"
      :grid="grid"
      :target-id="targetId"
      :busy="busy"
      @stage="emit('stage', $event)"
      @preview-affected="emit('preview-affected', $event)"
      @capability-placeable="emit('capability-placeable', $event)"
    />

    <!-- Special Actions (Escape, Stabilize, Land's Aid, Multiattack, Save Action, Form Change) -->
    <CombatSpecialActionsPane
      v-else-if="activeTab === 'special' && specialActions.length"
      :actions="specialActions"
      :current-actor="currentActor"
      :target-id="targetId"
      :busy="busy"
      :managed-sequence="managedSequence"
      @stage="emit('stage', $event)"
    />
  </div>
</template>

<style scoped>
</style>
