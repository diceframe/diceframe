<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Backpack, Footprints, Shield, Sparkles, Swords, Wand2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import CombatAttackPane from './CombatAttackPane.vue'
import CombatMoveDock from './CombatMoveDock.vue'
import CombatSpellPane from './CombatSpellPane.vue'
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
import type { GridCombat } from './useGridCombat'
import type { RulesetCombatAction, RulesetCombatActor } from './types'

const props = defineProps<{
  gameKey: string
  stateVersion: number
  actions: RulesetCombatAction[]
  currentActor: RulesetCombatActor | null
  tokens: BattleToken[]
  grid: GridCombat
  targetId: string
  distanceToTarget: number
  busy?: boolean
}>()

const activeTab = defineModel<'attack' | 'spell' | 'move' | 'item' | 'feature'>('tab', { required: true })
const spellRef = defineModel<string>('spellRef', { required: true })
const castOriginId = defineModel<string>('castOriginId', { required: true })

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'update:targetId': [id: string]
  'preview-affected': [ids: string[]]
}>()

const { t } = useAppLocale()
const moveDistance = ref(15)

const findAction = (type: string) => props.actions.find(r => r.type === type) || null
const attackAction = computed(() => findAction('attack'))
const spellAction = computed(() => findAction('cast_spell'))
const moveAction = computed(() => findAction('move'))
const itemAction = computed(() => findAction('activate_item'))
const cleaveAction = computed(() => findAction('cleave'))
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
  { id: 'attack' as const, label: t('combatWeaponLabel'), icon: Swords, show: Boolean(attackAction.value || actionLightRows.value.length || cleaveAction.value) },
  { id: 'spell' as const, label: t('combatSpellLabel'), icon: Wand2, show: Boolean(spellAction.value) },
  { id: 'move' as const, label: t('combatMoveBtn'), icon: Footprints, show: Boolean(moveAction.value) },
  { id: 'item' as const, label: t('combatItemTab'), icon: Backpack, show: Boolean(itemList.value.length) },
  { id: 'feature' as const, label: t('combatCapabilityLabel'), icon: Sparkles, show: Boolean(capabilityActions.value.length || capDock.formAction.value) },
].filter(tab => tab.show))

watch(tabs, visible => {
  if (visible.length && !visible.some(tab => tab.id === activeTab.value)) {
    activeTab.value = visible[0]!.id
  }
}, { immediate: true })
</script>

<template>
  <div class="space-y-3" data-testid="combat-action-dock">
    <!-- Tab Bar + Quick Simple Actions -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium cursor-pointer transition-colors"
          :class="activeTab === tab.id
            ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]'
            : 'border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]'"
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

    <!-- Active Dock Pane -->
    <CombatAttackPane
      v-if="activeTab === 'attack'"
      :attack-action="attackAction"
      :light-actions="actionLightRows"
      :cleave-action="cleaveAction"
      :target-id="targetId"
      :targets="attackAction?.targets || []"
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
      :busy="busy"
      @stage="emit('stage', $event)"
      @preview-affected="emit('preview-affected', $event)"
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
      <label class="block text-xs text-[var(--text-muted)] space-y-1">
        <span>{{ t('combatItemSelectLabel') }}</span>
        <select
          v-model="selectedItemKey"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
        >
          <option v-for="item in itemList" :key="itemDockRef(item)" :value="itemDockRef(item)">
            {{ item.name }}
            <template v-if="item.charges !== undefined"> ({{ item.charges }}/{{ item.max_charges ?? item.charges }})</template>
          </option>
        </select>
      </label>

      <ItemSpellSelect
        v-if="selectedItemSpells.length"
        v-model:spell="selectedItemSpellRef"
        :spells="selectedItemSpells"
      />

      <label v-if="itemTakesTarget(selectedItem)" class="block text-xs text-[var(--text-muted)] space-y-1">
        <span>{{ t('rulesetSelectTarget') }}</span>
        <select
          v-model="selectedItemTargetId"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">{{ t('combatNone') }}</option>
          <option v-for="tg in legalItemTargets" :key="tg.actor_id" :value="tg.actor_id">
            {{ tg.name }}
          </option>
        </select>
      </label>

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
      <label class="block text-xs text-[var(--text-muted)] space-y-1">
        <span>{{ t('combatCapabilityLabel') }}</span>
        <select
          v-model="capDock.selectedCapabilityId.value"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
        >
          <option v-for="cap in capabilityActions" :key="String(cap.capability_id)" :value="String(cap.capability_id)">
            {{ cap.label || cap.name || cap.capability_id }}
            <template v-if="cap.costs?.length"> · {{ capDock.capabilityCostLabel(cap) }}</template>
          </option>
        </select>
      </label>

      <label
        v-if="capDock.selectedCapability.value?.requires_target"
        class="block text-xs text-[var(--text-muted)] space-y-1"
      >
        <span>{{ t('rulesetSelectTarget') }}</span>
        <select
          v-model="capDock.capabilityTargetId.value"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
        >
          <option value="">{{ t('combatNone') }}</option>
          <option v-for="tg in capDock.capabilityTargets.value" :key="tg.actor_id" :value="tg.actor_id">
            {{ tg.name }}
          </option>
        </select>
      </label>

      <label
        v-if="capDock.selectedCapability.value?.payload && capDock.capabilityPayloadOptions().length"
        class="block text-xs text-[var(--text-muted)] space-y-1"
      >
        <span>{{ t('combatCapabilityOptionLabel') }}</span>
        <select
          v-model="capDock.capabilityPayloadChoice.value"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
        >
          <option v-for="opt in capDock.capabilityPayloadOptions()" :key="String(opt)" :value="opt">
            {{ capDock.capabilityPayloadLabel(opt) }}
          </option>
        </select>
      </label>

      <label
        v-if="capDock.selectedCapability.value?.target_kind === 'position'"
        class="block text-xs text-[var(--text-muted)] space-y-1"
      >
        <span>{{ t('combatCapabilityOriginFt') }}</span>
        <input
          v-model.number="capDock.capabilityOrigin.value"
          type="number"
          step="5"
          class="w-28 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs font-mono"
        >
      </label>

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
