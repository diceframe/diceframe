<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Backpack } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import ItemSpellSelect from './ItemSpellSelect.vue'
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
  busy?: boolean
}>()

const emit = defineEmits<{
  stage: [payload: JsonRecord]
}>()

const { t } = useAppLocale()

// Magic Item state
const selectedItemKey = ref('')
const selectedItemTargetId = ref('')
const selectedItemSpellRef = ref('')

const itemList = computed(() => props.action?.items || [])
const selectedItem = computed(() => itemList.value.find(it => itemDockRef(it) === selectedItemKey.value) || itemList.value[0] || null)
const legalItemTargets = computed(() => itemTargetsFor(props.action?.targets, selectedItem.value))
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
  if (!props.action || !item) return
  const chosenSpell = itemSpellFor(item, selectedItemSpellRef.value)
  const payload = itemActivationPayload({
    type: 'activate_item',
    actorId: String(props.action.actor_id || ''),
    itemRef: itemDockRef(item),
    needsTarget: itemTakesTarget(item, selectedItemSpellRef.value),
    targetId: selectedItemTargetId.value,
    spell: chosenSpell?.spell,
    slotLevel: chosenSpell?.slot_level,
  })
  if (payload) emit('stage', payload)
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

    <ItemSpellSelect
      v-if="selectedItemSpells.length"
      v-model:spell="selectedItemSpellRef"
      :spells="selectedItemSpells"
    />

    <DfField
      v-if="itemTakesTarget(selectedItem, selectedItemSpellRef)"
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
      <span>{{ t(selectedItem?.action === 'deactivate' ? 'combatDeactivateItemBtn' : 'combatActivateItemBtn') }}</span>
    </DfButton>
  </div>
</template>
