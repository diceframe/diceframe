<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Backpack, Diamond, Footprints, Play, Shield, Sparkles, Square, Swords, Triangle, Wand2, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import CombatAttackPane from './CombatAttackPane.vue'
import CombatMoveDock from './CombatMoveDock.vue'
import CombatSpellPane from './CombatSpellPane.vue'
import EnemySpellcastingPane from './EnemySpellcastingPane.vue'
import ItemSpellSelect from './ItemSpellSelect.vue'
import type { BattleToken } from './battleView'
import {
  itemActivationPayload,
  itemDockRef,
  itemReadyToStage,
  itemSpellFor,
  itemSpellKey,
  itemSpells,
  itemTakesTarget,
  itemTargetsFor,
  lightRowsForTab,
} from './combatSupport'
import { useCapabilityDock } from './useCapabilityDock'
import type { TeleportCast } from './useTeleportCast'
import type { GridCombat, PlaceableArea } from './useGridCombat'
import type { RulesetCombatAction, RulesetCombatActor } from '@/features/rulesets/contracts/playContract'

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
  targetId: string
  distanceToTarget: number
  isGm?: boolean
  busy?: boolean
  fullscreen?: boolean
}>()

const activeTab = defineModel<'attack' | 'spell' | 'move' | 'item' | 'feature' | 'enemy_spellcasting'>('tab', { required: true })
const spellRef = defineModel<string>('spellRef', { required: true })
const castOriginId = defineModel<string>('castOriginId', { required: true })

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'update:targetId': [id: string]
  'preview-affected': [ids: string[]]
  'enemy-placeable': [value: PlaceableArea | null]
}>()

const { t } = useAppLocale()
const moveDistance = ref(15)

function numberInput(raw: string | number): number {
  if (typeof raw === 'number') return raw
  // Keep non-numeric drafts ('' / '1.') instead of coercing to 0 so controlled
  // DfInput fields do not rewrite themselves while the user is typing.
  const parsed = parseFloat(raw)
  return (Number.isNaN(parsed) ? raw : parsed) as unknown as number
}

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

const simpleActions = computed(() => (
  (['dash', 'dodge', 'disengage', 'hide', 'death_save'] as const)
    .map(type => ({ type, row: findAction(type) }))
    .filter((entry): entry is { type: 'dash' | 'dodge' | 'disengage' | 'hide' | 'death_save'; row: RulesetCombatAction } => Boolean(entry.row))
))

// Entering/leaving enemy spellcasting drops stale player-spell preview ids.
watch(activeTab, (tab, prev) => { if (tab === 'enemy_spellcasting' || prev === 'enemy_spellcasting') emit('preview-affected', []) })

const capabilityActions = computed(() => props.actions.filter(r => (
  r.type === 'class_capability' || r.type === 'capability'
)))

const capDock = useCapabilityDock({
  actions: capabilityActions,
  currentActor: computed(() => props.currentActor || undefined),
  stage: payload => emit('stage', payload),
})

watch(capabilityActions, rows => {
  if (!rows.some(r => r.capability_id === capDock.selectedCapabilityId.value)) {
    capDock.selectedCapabilityId.value = String(rows[0]?.capability_id || '')
  }
  capDock.syncCapabilityPayload()
  capDock.syncFormChoice()
}, { immediate: true })

watch(() => props.targetId, id => {
  if (id && capDock.capabilityTargets.value.some(tg => tg.actor_id === id)) {
    capDock.capabilityTargetId.value = id
  }
}, { immediate: true })

// Magic Item state
const selectedItemKey = ref('')
const selectedItemTargetId = ref('')
const selectedItemSpellRef = ref('')

const itemList = computed(() => itemAction.value?.items || [])
const selectedItem = computed(() => itemList.value.find(it => itemDockRef(it) === selectedItemKey.value) || itemList.value[0] || null)
const legalItemTargets = computed(() => itemTargetsFor(itemAction.value?.targets, selectedItem.value))
const selectedItemSpells = computed(() => itemSpells(selectedItem.value))

watch(itemList, list => {
  if (!list.some(it => itemDockRef(it) === selectedItemKey.value)) {
    selectedItemKey.value = itemDockRef(list[0])
  }
}, { immediate: true })

watch(selectedItem, item => {
  const spells = itemSpells(item)
  if (!itemSpellFor(item, selectedItemSpellRef.value)) {
    selectedItemSpellRef.value = spells.length ? itemSpellKey(spells[0]!) : ''
  }
  if (!legalItemTargets.value.some(tg => tg.actor_id === selectedItemTargetId.value)) {
    selectedItemTargetId.value = legalItemTargets.value[0]?.actor_id || ''
  }
}, { immediate: true })

const canStageItem = computed(() => itemReadyToStage(
  selectedItem.value,
  selectedItemTargetId.value,
  selectedItemSpellRef.value,
))

function stageItem(): void {
  const item = selectedItem.value
  if (!itemAction.value || !item) return
  const chosenSpell = itemSpellFor(item, selectedItemSpellRef.value)
  const payload = itemActivationPayload({
    type: 'activate_item',
    actorId: String(itemAction.value.actor_id || ''),
    itemRef: itemDockRef(item),
    needsTarget: itemTakesTarget(item),
    targetId: selectedItemTargetId.value,
    spell: chosenSpell?.spell,
    slotLevel: chosenSpell?.slot_level,
  })
  if (payload) emit('stage', payload)
}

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

function simpleLabel(type: string): string {
  if (type === 'dash') return t('combatDash')
  if (type === 'dodge') return t('combatDodge')
  if (type === 'disengage') return t('combatDisengage')
  if (type === 'hide') return t('combatHide')
  if (type === 'death_save') return t('combatDeathSave')
  return type
}

const tabs = computed(() => [
  { id: 'attack' as const, label: t('combatWeaponLabel'), icon: Swords, show: Boolean(attackAction.value || familiarAttackAction.value || actionLightRows.value.length || cleaveAction.value) },
  { id: 'spell' as const, label: t('combatSpellLabel'), icon: Wand2, show: Boolean(spellAction.value) },
  // Server projects `spellcasting` only for the acting enemy when the viewer may use it.
  { id: 'enemy_spellcasting' as const, label: t('combatEnemySpellcastingLabel'), icon: Wand2, show: Boolean(enemyCastingAction.value) },
  { id: 'move' as const, label: t('combatMoveBtn'), icon: Footprints, show: Boolean(moveAction.value) },
  { id: 'item' as const, label: t('combatItemTab'), icon: Backpack, show: Boolean(itemList.value.length) },
  { id: 'feature' as const, label: t('combatCapabilityLabel'), icon: Sparkles, show: Boolean(capabilityActions.value.length || capDock.formAction.value) },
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
    :class="fullscreen ? 'max-h-[42vh] overflow-y-auto' : ''"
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
          @click="emit('stage', { type: 'combat.end' })"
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
          :key="item.type"
          size="xs"
          variant="outline"
          :loading="busy"
          @click="emit('stage', { type: item.type, actor_id: item.row.actor_id })"
        >
          <Shield class="h-3 w-3" />
          <span>{{ simpleLabel(item.type) }}</span>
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

    <!-- Magic Item Activation -->
    <div
      v-else-if="activeTab === 'item' && itemList.length"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5"
    >
      <DfField for-id="combat-dock-item-select" :label="t('combatItemSelectLabel')" class="space-y-1">
        <DfSelect id="combat-dock-item-select" v-model="selectedItemKey" size="xs" class="rounded-lg">
          <option v-for="item in itemList" :key="itemDockRef(item)" :value="itemDockRef(item)">
            {{ item.name }}
            <template v-if="item.charges !== undefined"> ({{ item.charges }}/{{ item.max_charges ?? item.charges }})</template>
          </option>
        </DfSelect>
      </DfField>

      <ItemSpellSelect
        v-if="selectedItemSpells.length"
        v-model:spell="selectedItemSpellRef"
        :spells="selectedItemSpells"
      />

      <DfField
        v-if="itemTakesTarget(selectedItem)"
        for-id="combat-dock-item-target"
        :label="t('rulesetSelectTarget')"
        class="space-y-1"
      >
        <DfSelect id="combat-dock-item-target" v-model="selectedItemTargetId" size="xs" class="rounded-lg">
          <option value="">{{ t('combatNone') }}</option>
          <option v-for="tg in legalItemTargets" :key="tg.actor_id" :value="tg.actor_id">
            {{ tg.name }}
          </option>
        </DfSelect>
      </DfField>

      <DfButton size="xs" variant="primary" :disabled="!canStageItem || busy" :loading="busy" @click="stageItem">
        <Backpack class="h-3.5 w-3.5" />
        <span>{{ t('combatActivateItemBtn') }}</span>
      </DfButton>
    </div>

    <!-- Class Features & Capabilities (Wild Shape, Pact Weapon, etc.) -->
    <div
      v-else-if="activeTab === 'feature' && capabilityActions.length"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5"
    >
      <DfField for-id="combat-dock-capability" :label="t('combatCapabilityLabel')" class="space-y-1">
        <DfSelect id="combat-dock-capability" v-model="capDock.selectedCapabilityId.value" size="xs" class="rounded-lg">
          <option v-for="cap in capabilityActions" :key="String(cap.capability_id)" :value="String(cap.capability_id)">
            {{ cap.label || cap.name || cap.capability_id }}
            <template v-if="cap.costs?.length"> · {{ capDock.capabilityCostLabel(cap) }}</template>
          </option>
        </DfSelect>
      </DfField>

      <DfField
        v-if="capDock.selectedCapability.value?.requires_target"
        for-id="combat-dock-capability-target"
        :label="t('rulesetSelectTarget')"
        class="space-y-1"
      >
        <DfSelect id="combat-dock-capability-target" v-model="capDock.capabilityTargetId.value" size="xs" class="rounded-lg">
          <option value="">{{ t('combatNone') }}</option>
          <option v-for="tg in capDock.capabilityTargets.value" :key="tg.actor_id" :value="tg.actor_id">
            {{ tg.name }}
          </option>
        </DfSelect>
      </DfField>

      <DfField
        v-if="capDock.selectedCapability.value?.payload && capDock.capabilityPayloadOptions().length"
        for-id="combat-dock-capability-payload"
        :label="t('combatCapabilityOptionLabel')"
        class="space-y-1"
      >
        <DfSelect
          id="combat-dock-capability-payload"
          v-model="capDock.capabilityPayloadChoice.value"
          size="xs"
          class="rounded-lg"
        >
          <option v-for="opt in capDock.capabilityPayloadOptions()" :key="String(opt)" :value="opt">
            {{ capDock.capabilityPayloadLabel(opt) }}
          </option>
        </DfSelect>
      </DfField>

      <DfField
        v-if="capDock.selectedCapability.value?.target_kind === 'position'"
        for-id="combat-dock-capability-origin"
        :label="t('combatCapabilityOriginFt')"
        class="space-y-1"
      >
        <DfInput
          id="combat-dock-capability-origin"
          type="number"
          step="5"
          class="w-28 h-8 rounded-lg font-mono text-xs"
          :model-value="capDock.capabilityOrigin.value"
          @update:model-value="capDock.capabilityOrigin.value = numberInput($event)"
        />
      </DfField>

      <DfButton
        size="xs"
        variant="primary"
        :disabled="!capDock.selectedCapability.value || busy"
        :loading="busy"
        @click="capDock.selectedCapability.value && capDock.stageCapability(capDock.selectedCapability.value)"
      >
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('rulesetExecuteAction') }}</span>
      </DfButton>
    </div>
  </div>
</template>

<style scoped>
</style>
