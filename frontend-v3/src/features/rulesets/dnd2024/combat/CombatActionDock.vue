<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Backpack, ChevronDown, ChevronUp, Diamond, Footprints, Layers, LayoutList, Play, Shield, Sparkles, Square, Swords, Triangle, Wand2, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSegmented from '@/components/ui/DfSegmented.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { CharacterPortrait } from '@/api/types'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import CombatActionHand from './CombatActionHand.vue'
import CombatAttackPane from './CombatAttackPane.vue'
import CombatCapabilityPane from './CombatCapabilityPane.vue'
import CombatMoveDock from './CombatMoveDock.vue'
import CombatSpellPane from './CombatSpellPane.vue'
import CombatItemPanel from './CombatItemPanel.vue'
import CombatSpecialActionsPane from './CombatSpecialActionsPane.vue'
import EnemySpellcastingPane from './EnemySpellcastingPane.vue'
import type { BattleToken } from './battleView'
import type { CombatDockTab } from './combatActionCards'
import { lightRowsForTab } from './combatSupport'
import type { TeleportCast } from './useTeleportCast'
import type { GridCombat, PlaceableArea } from './useGridCombat'
import type { RulesetCombatAction, RulesetCombatActor, RulesetSceneObject } from '@/features/rulesets/contracts/playContract'
const DOCK_MODE_STORAGE_KEY = 'diceframe.combat.dockMode'
type DockMode = 'cards' | 'classic'
function loadDockMode(): DockMode {
  try {
    const saved = typeof window !== 'undefined' ? window.localStorage?.getItem(DOCK_MODE_STORAGE_KEY) : null
    if (saved === 'classic' || saved === 'cards') return saved
  } catch { /* ignore */ }
  return 'cards'
}

const props = defineProps<{
  gameKey: string
  ruleId?: string
  stateVersion: number
  actions: RulesetCombatAction[]
  currentActor: RulesetCombatActor | null
  currentActorPortrait?: CharacterPortrait | null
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
}>()

const activeTab = defineModel<CombatDockTab>('tab', { required: true })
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
const dockMode = ref<DockMode>(loadDockMode())
const handCollapsed = ref(false)

const isFloatingCards = computed(() => Boolean(props.fullscreen && dockMode.value === 'cards'))
const dockModeOptions = computed(() => [
  { id: 'cards', label: t('combatHandViewCards'), icon: Layers },
  { id: 'classic', label: t('combatHandViewClassic'), icon: LayoutList },
])

function setDockMode(value: string): void {
  if (value !== 'cards' && value !== 'classic') return
  dockMode.value = value
  if (value === 'classic') handCollapsed.value = false
  try {
    if (typeof window !== 'undefined') window.localStorage?.setItem(DOCK_MODE_STORAGE_KEY, value)
  } catch { /* ignore */ }
}

const findAction = (type: string) => props.actions.find(r => r.type === type) || null
const attackAction = computed(() => findAction('attack'))
const familiarAttackAction = computed(() => findAction('familiar_attack'))
const attackPaneTargets = computed<RulesetCombatActor[]>(() => (
  attackAction.value?.targets?.length ? attackAction.value.targets : (familiarAttackAction.value?.targets || [])
))
const familiarPaneTargets = computed<RulesetCombatActor[]>(() => (
  familiarAttackAction.value?.targets?.length ? familiarAttackAction.value.targets : (attackAction.value?.targets || [])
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
const showHeaderBar = computed(() => Boolean(props.currentActor || endTurnAction.value || canEndCombat.value || props.economy || hasAnyControl.value))
const ECON_PILL_ACTIVE: Record<'warning' | 'success' | 'info', string> = {
  warning: 'border-[var(--warning)]/50 bg-[var(--warning-soft)] text-[var(--warning)]',
  success: 'border-[var(--success)]/50 bg-[var(--success-soft)] text-[var(--success)]',
  info: 'border-[var(--info)]/50 bg-[var(--info-soft)] text-[var(--info)]',
}
const ECON_PILL_IDLE = 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)] opacity-60'
const econPillClass = (active?: boolean, tone: 'warning' | 'success' | 'info' = 'warning') => (
  active ? ECON_PILL_ACTIVE[tone] : ECON_PILL_IDLE
)
</script>

<template>
  <div
    :class="isFloatingCards
      ? 'bg-transparent border-0 shadow-none p-0 space-y-1.5 overflow-visible'
      : [
        'rounded-2xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl p-2 sm:p-2.5 space-y-1.5 sm:space-y-2 shadow-[0_16px_42px_rgba(0,0,0,0.42)]',
        fullscreen && dockMode === 'classic' ? 'max-h-[54dvh] overflow-y-auto' : 'overflow-visible',
      ]"
    data-testid="combat-action-dock"
  >
    <!-- Header Bar: independent floating capsule strip in fullscreen cards mode -->
    <div
      v-if="showHeaderBar"
      :class="isFloatingCards ? 'flex justify-center md:justify-end px-0.5' : ''"
    >
      <div
        class="flex items-center justify-between gap-1.5 sm:gap-2 min-w-0"
        :class="isFloatingCards
          ? 'df-liquid-pill inline-flex max-w-full rounded-full px-2 sm:px-2.5 py-1'
          : 'flex-wrap pb-1.5 border-b border-[var(--border-subtle)]'"
      >
        <div class="flex items-center gap-1.5 sm:gap-2 min-w-0 overflow-x-auto df-no-scrollbar">
          <div v-if="currentActor" class="hidden sm:flex items-center gap-1.5 min-w-0 shrink-0">
            <PortraitImage
              :portrait="currentActorPortrait"
              :rule-id="ruleId"
              :seed="currentActor.actor_id || currentActor.name"
              :name="currentActor.name"
              :fallback-mode="currentActor.kind === 'enemy' ? 'hostile' : 'builtin'"
              :size="isFloatingCards ? 24 : 28"
              class="ring-1 ring-[var(--accent-strong)] shrink-0"
            />
            <div class="min-w-0 leading-tight">
              <div class="text-[11.5px] font-bold text-[var(--text-primary)] truncate max-w-[108px]">{{ currentActor.name }}</div>
              <div v-if="!isFloatingCards" class="text-[10.5px] font-mono text-[var(--text-muted)]">
                HP {{ currentActor.hp ?? '?' }}/{{ currentActor.max_hp ?? '?' }}
              </div>
            </div>
          </div>

          <div v-if="economy" class="flex flex-nowrap items-center gap-1 text-[10.5px] sm:text-[11px] font-mono shrink-0">
            <span
              class="inline-flex items-center gap-0.5 sm:gap-1 px-1.5 sm:px-2 py-0.5 rounded-full border whitespace-nowrap shrink-0"
              :class="econPillClass(economy.action, 'warning')"
            >
              <Diamond class="h-2.5 w-2.5 sm:h-3 sm:w-3 fill-current shrink-0" />
              <span class="hidden sm:inline">{{ t('combatActionEcon') }}</span>
              <span>{{ economy.action ? '1' : '0' }}</span>
            </span>
            <span
              class="inline-flex items-center gap-0.5 sm:gap-1 px-1.5 sm:px-2 py-0.5 rounded-full border whitespace-nowrap shrink-0"
              :class="econPillClass(economy.bonus_action, 'success')"
            >
              <Triangle class="h-2.5 w-2.5 sm:h-3 sm:w-3 fill-current shrink-0" />
              <span class="hidden sm:inline">{{ t('combatBonusEcon') }}</span>
              <span>{{ economy.bonus_action ? '1' : '0' }}</span>
            </span>
            <span
              v-if="economy.reaction !== undefined"
              class="inline-flex items-center gap-0.5 sm:gap-1 px-1.5 sm:px-2 py-0.5 rounded-full border whitespace-nowrap shrink-0"
              :class="econPillClass(economy.reaction, 'info')"
            >
              <Zap class="h-2.5 w-2.5 sm:h-3 sm:w-3 fill-current shrink-0" />
              <span class="hidden sm:inline">{{ t('combatReactionEcon') }}</span>
              <span>{{ economy.reaction ? '1' : '0' }}</span>
            </span>
            <span class="inline-flex items-center gap-0.5 sm:gap-1 px-1.5 sm:px-2 py-0.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] whitespace-nowrap shrink-0">
              <Footprints class="h-2.5 w-2.5 sm:h-3 sm:w-3 shrink-0" />
              <span>{{ Number(economy.movement ?? 0) }}<span class="hidden sm:inline">&nbsp;</span>{{ t('combatFeetUnit') }}</span>
            </span>
          </div>
        </div>

        <div class="flex items-center gap-1" :class="isFloatingCards ? 'shrink-0' : 'flex-wrap'">
          <DfSegmented
            v-if="hasAnyControl"
            :model-value="dockMode"
            :options="dockModeOptions"
            :aria-label="t('combatHandViewSwitch')"
            size="sm"
            class="flex-nowrap"
            data-testid="combat-dock-mode-switch"
            @update:model-value="setDockMode"
          />
          <DfButton
            v-if="hasAnyControl && dockMode === 'cards'"
            size="xs"
            variant="ghost"
            class="h-7 px-1.5 sm:px-2 rounded-full shrink-0"
            :aria-expanded="handCollapsed ? 'false' : 'true'"
            :aria-label="handCollapsed ? t('combatHandExpandCards') : t('combatHandFoldCards')"
            :title="handCollapsed ? t('combatHandExpandCards') : t('combatHandFoldCards')"
            data-testid="combat-hand-fold-toggle"
            @click="handCollapsed = !handCollapsed"
          >
            <ChevronUp v-if="handCollapsed" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <ChevronDown v-else class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span class="hidden sm:inline text-[11px]">{{ handCollapsed ? t('combatHandExpandCards') : t('combatHandFoldCards') }}</span>
          </DfButton>
          <DfButton
            v-if="endTurnAction"
            size="xs"
            variant="primary"
            :class="[dockMode === 'cards' ? 'hidden md:inline-flex' : '', isFloatingCards ? 'h-7 rounded-full px-2.5 text-[11.5px]' : ''].filter(Boolean).join(' ')"
            :loading="busy"
            @click="emit('stage', { type: 'end_turn', actor_id: endTurnAction.actor_id })"
          >
            <Play class="h-3 w-3" />
            <span>{{ t('combatEndTurn') }}</span>
          </DfButton>
          <DfButton
            v-if="canEndCombat"
            size="xs"
            variant="danger"
            :class="[fullscreen ? 'hidden md:inline-flex' : '', isFloatingCards ? 'h-7 rounded-full px-2.5 text-[11.5px]' : ''].filter(Boolean).join(' ')"
            :loading="busy"
            data-testid="combat-dock-end-battle"
            @click="emit('end-combat')"
          >
            <Square class="h-3 w-3" />
            <span>{{ t('combatEndBattle') }}</span>
          </DfButton>
        </div>
      </div>
    </div>

    <!-- Waiting state when no actions are currently available -->
    <div
      v-if="!hasAnyControl"
      class="flex justify-center"
      data-testid="combat-dock-waiting"
    >
      <div
        class="py-1.5 px-3 text-xs text-[var(--text-muted)] text-center"
        :class="isFloatingCards ? 'df-liquid-pill rounded-full' : ''"
      >
        {{ t('combatDockAwaitingWindow') }}
      </div>
    </div>

    <!-- Card Hand View (Default) -->
    <template v-else-if="dockMode === 'cards'">
      <CombatActionHand
        v-show="!handCollapsed"
        v-model:tab="activeTab"
        v-model:spell-ref="spellRef"
        v-model:cast-origin-id="castOriginId"
        v-model:move-distance="moveDistance"
        :game-key="gameKey"
        :state-version="stateVersion"
        :actions="actions"
        :current-actor="currentActor"
        :economy="economy"
        :tokens="tokens"
        :grid="grid"
        :teleport="teleport"
        :scene-objects="sceneObjects"
        :target-id="targetId"
        :distance-to-target="distanceToTarget"
        :busy="busy"
        :floating="isFloatingCards"
        :compact="!fullscreen"
        :attack-targets="attackPaneTargets"
        :familiar-targets="familiarPaneTargets"
        :special-actions="specialActions"
        :capability-actions="capabilityActions"
        @stage="emit('stage', $event)"
        @update:target-id="emit('update:targetId', $event)"
        @preview-affected="emit('preview-affected', $event)"
        @enemy-placeable="emit('enemy-placeable', $event)"
        @capability-placeable="emit('capability-placeable', $event)"
      />
    </template>

    <!-- Classic Tabbed Bar View -->
    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div v-if="tabs.length" class="flex flex-wrap gap-1.5">
          <DfButton
            v-for="tab in tabs"
            :key="tab.id"
            size="xs"
            :variant="activeTab === tab.id ? 'accent-soft' : 'outline'"
            :aria-pressed="activeTab === tab.id"
            class="rounded-xl"
            @click="activeTab = tab.id"
          >
            <component :is="tab.icon" class="h-3.5 w-3.5" />
            <span>{{ tab.label }}</span>
          </DfButton>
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
      <CombatSpecialActionsPane
        v-else-if="activeTab === 'special' && specialActions.length"
        :actions="specialActions"
        :current-actor="currentActor"
        :target-id="targetId"
        :busy="busy"
        @stage="emit('stage', $event)"
      />
    </template>
  </div>
</template>

<style scoped>
</style>
