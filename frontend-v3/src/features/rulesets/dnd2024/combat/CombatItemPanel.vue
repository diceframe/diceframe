<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Backpack } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import ItemSpellSelect from './ItemSpellSelect.vue'
import WishBranchControls from '../wish/WishBranchControls.vue'
import RemoveConditionSelect from '../removal/RemoveConditionSelect.vue'
import { removeConditionSelectionValid } from '../removal/removalCondition'
import { buildWishPayloadFields, initialWishBranchState, wishBranchStateValid, type WishBranchState } from '@/features/rulesets/dnd2024/wish/wishContract'
import {
  itemActivationPayload,
  itemDockRef,
  itemReadyToStage,
  itemSpellFor,
  itemSpellKey,
  itemSpells,
  itemTakesTarget,
  itemTargetsFor,
} from './combatSupport'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  action: RulesetCombatAction | null
  gridMode?: boolean
  busy?: boolean
}>()

const emit = defineEmits<{
  stage: [payload: JsonRecord]
}>()

const { t } = useAppLocale()

// Magic Item state
const selectedItemKey = ref('')
const selectedItemTargetId = ref('')
const chosenIds = ref<string[]>([])
const selectedItemSpellRef = ref('')
const removeCondition = ref('')
const itemAngle = ref<string | number>('')
const wishState = ref<WishBranchState>(initialWishBranchState())

const itemList = computed(() => props.action?.items || [])
const selectedItem = computed(() => itemList.value.find(it => itemDockRef(it) === selectedItemKey.value) || itemList.value[0] || null)
const legalItemTargets = computed(() => itemTargetsFor(props.action?.targets, selectedItem.value))
const multiTarget = computed(() => selectedItem.value?.target === 'creatures')

watch([selectedItemKey, () => props.action?.actor_id], () => { chosenIds.value = [] })
watch(legalItemTargets, targets => {
  const ids = new Set(targets.map(t => t.actor_id))
  chosenIds.value = chosenIds.value.filter(id => ids.has(id))
})

function toggleCreature(id: string) {
  chosenIds.value = chosenIds.value.includes(id)
    ? chosenIds.value.filter(value => value !== id)
    : [...chosenIds.value, id]
}

const selectedItemSpells = computed(() => itemSpells(selectedItem.value))
const selectedItemSpell = computed(() => itemSpellFor(selectedItem.value, selectedItemSpellRef.value))
const hasWishBranches = computed(() => Boolean(selectedItemSpell.value?.branches?.length))
const needsAim = computed(() => props.gridMode && selectedItem.value?.area_aim === 'angle')
const direction = computed(() => {
  if (!needsAim.value || String(itemAngle.value).trim() === '') return undefined
  const angle = Number(itemAngle.value)
  return Number.isFinite(angle) && angle >= -180 && angle <= 180 ? angle : undefined
})

watch(itemList, list => {
  if (!list.some(it => itemDockRef(it) === selectedItemKey.value)) {
    selectedItemKey.value = itemDockRef(list[0])
  }
}, { immediate: true })

watch(selectedItem, (item, prev) => {
  if (itemDockRef(item) !== itemDockRef(prev)) {
    wishState.value = initialWishBranchState()
    itemAngle.value = ''
  }
  const spells = itemSpells(item)
  if (!itemSpellFor(item, selectedItemSpellRef.value)) {
    selectedItemSpellRef.value = spells.length ? itemSpellKey(spells[0]!) : ''
  }
  if (!legalItemTargets.value.some(tg => tg.actor_id === selectedItemTargetId.value)) {
    selectedItemTargetId.value = legalItemTargets.value[0]?.actor_id || ''
  }
}, { immediate: true })

watch([selectedItemKey, selectedItemSpellRef], () => {
  if (!selectedItemSpell.value?.remove_condition_choices?.length) {
    removeCondition.value = ''
  }
})

const canStageItem = computed(() => {
  if (multiTarget.value && !chosenIds.value.length) return false
  if (needsAim.value && direction.value === undefined) return false
  if (hasWishBranches.value) {
    const row = selectedItemSpell.value
    return wishBranchStateValid(
      wishState.value, row?.branches, row?.replicate_options, 'item',
      props.action?.targets || [], String(props.action?.actor_id || ''),
    )
  }
  const row = selectedItemSpell.value
  if (row?.remove_condition_choices?.length && !removeConditionSelectionValid(
    row.remove_condition_choices, removeCondition.value,
    selectedItemTargetId.value || String(props.action?.actor_id || ''), props.action?.targets || [],
  )) return false
  return itemReadyToStage(selectedItem.value, selectedItemTargetId.value, selectedItemSpellRef.value)
})

function stageItem(): void {
  const item = selectedItem.value
  if (!props.action || !item || !canStageItem.value) return
  const chosenSpell = itemSpellFor(item, selectedItemSpellRef.value)
  const branchFields = hasWishBranches.value
    ? buildWishPayloadFields({
        state: wishState.value,
        branches: chosenSpell?.branches,
        replicateOptions: chosenSpell?.replicate_options || [],
        context: 'item',
        actorId: String(props.action.actor_id || ''),
      })
    : null
  const payload = itemActivationPayload({
    type: 'activate_item',
    actorId: String(props.action.actor_id || ''),
    itemRef: itemDockRef(item),
    needsTarget: !hasWishBranches.value && itemTakesTarget(item, selectedItemSpellRef.value),
    targetId: selectedItemTargetId.value,
    targetIds: multiTarget.value ? chosenIds.value : undefined,
    spell: chosenSpell?.spell,
    slotLevel: chosenSpell?.slot_level,
    branch: branchFields?.branch || null,
    replicate: branchFields?.replicate || null,
    wishText: branchFields && 'wish_text' in branchFields ? branchFields.wish_text : undefined,
    removeCondition: !hasWishBranches.value && chosenSpell?.remove_condition_choices?.length
      ? removeCondition.value
      : undefined,
  })
  if (payload) emit('stage', direction.value === undefined ? payload : { ...payload, direction_deg: direction.value })
}
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
    <DfField for-id="combat-dock-item-select" :label="t('combatItemSelectLabel')" class="space-y-1">
      <DfSelect id="combat-dock-item-select" v-model="selectedItemKey" size="xs" class="rounded-lg">
        <option v-for="item in itemList" :key="itemDockRef(item)" :value="itemDockRef(item)">
          {{ item.name }}
          <template v-if="item.charges !== undefined"> ({{ item.charges }}/{{ item.max_charges ?? item.charges }})</template>
        </option>
      </DfSelect>
    </DfField>

    <DfField v-if="needsAim" for-id="combat-item-aim" :label="t('combatItemAimAngle')">
      <DfInput id="combat-item-aim" v-model.number="itemAngle" type="number" :min="-180" :max="180" :step="1" size="xs" />
    </DfField>

    <ItemSpellSelect
      v-if="selectedItemSpells.length"
      v-model:spell="selectedItemSpellRef"
      :spells="selectedItemSpells"
    />

    <WishBranchControls
      v-if="hasWishBranches && selectedItemSpell?.branches"
      v-model="wishState"
      context="item"
      :branches="selectedItemSpell.branches"
      :replicate-options="selectedItemSpell.replicate_options || []"
      :targets="action?.targets || []"
      :actor-id="String(action?.actor_id || '')"
      :busy="busy"
    />

    <fieldset v-if="multiTarget" class="flex flex-wrap gap-1.5">
      <legend class="mb-1 text-xs">{{ t('rulesetSelectTarget') }}</legend>
      <DfButton
        v-for="target in legalItemTargets" :key="target.actor_id"
        size="xs" :variant="chosenIds.includes(target.actor_id) ? 'primary' : 'outline'"
        :aria-pressed="chosenIds.includes(target.actor_id)" :disabled="busy"
        @click="toggleCreature(target.actor_id)"
      >{{ target.name }}</DfButton>
    </fieldset>

    <DfField
      v-if="!hasWishBranches && itemTakesTarget(selectedItem, selectedItemSpellRef)"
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

    <RemoveConditionSelect
      v-if="!hasWishBranches && selectedItemSpell?.remove_condition_choices?.length"
      v-model="removeCondition"
      :choices="selectedItemSpell.remove_condition_choices"
      :target-id="selectedItemTargetId || String(action?.actor_id || '')"
      :targets="action?.targets || []"
    />

    <DfButton size="xs" variant="primary" :disabled="!canStageItem || busy" :loading="busy" @click="stageItem">
      <Backpack class="h-3.5 w-3.5" />
      <span>{{ t(selectedItem?.action === 'deactivate' ? 'combatDeactivateItemBtn' : 'combatActivateItemBtn') }}</span>
    </DfButton>
  </div>
</template>
