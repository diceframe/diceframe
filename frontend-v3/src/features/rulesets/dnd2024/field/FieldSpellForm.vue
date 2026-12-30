<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import WishBranchControls from '../wish/WishBranchControls.vue'
import RemoveConditionSelect from '../removal/RemoveConditionSelect.vue'
import { removeConditionSelectionValid } from '../removal/removalCondition'
import FieldSpellText from './FieldSpellText.vue'
import { castingTimeModeLabelKey, fieldSpellPayload } from './fieldPanelHelpers'
import {
  buildFieldWishCastPayload,
  initialWishBranchState,
  wishBranchStateValid,
  type WishBranchState,
} from '@/features/rulesets/dnd2024/wish/wishContract'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatSpell,
} from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  spellAction: RulesetCombatAction
  selectedSpell: RulesetCombatSpell | null
  targets?: RulesetCombatActor[]
  busy?: boolean
}>(), {
  targets: () => [],
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
}>()

const spellRef = defineModel<string>('spellRef', { required: true })
const targetId = defineModel<string>('targetId', { required: true })

const { t } = useAppLocale()
const slotLevel = ref(0)
const ritual = ref(false)
const castingTimeMode = ref('')
const declarationLabel = ref('')
const removeCondition = ref('')
const wishState = ref<WishBranchState>(initialWishBranchState())

const spellRows = computed<RulesetCombatSpell[]>(() => props.spellAction.spells || [])
const isWishBranch = computed(() => Boolean(props.selectedSpell?.branches?.length))

watch(() => props.selectedSpell, spell => {
  const levels = spell?.available_slot_levels || []
  slotLevel.value = levels.find(level => level > 0) ?? levels[0] ?? 0
  ritual.value = Boolean(spell?.ritual_only)
  castingTimeMode.value = spell?.casting_time_modes?.[0]?.id || ''
  declarationLabel.value = ''
  removeCondition.value = ''
  wishState.value = initialWishBranchState()
}, { immediate: true })

const canSubmit = computed(() => {
  if (props.busy || !props.selectedSpell) return false
  if (isWishBranch.value) {
    return wishBranchStateValid(
      wishState.value, props.selectedSpell.branches,
      props.selectedSpell.replicate_options, 'field',
      props.targets, String(props.spellAction.actor_id || ''),
    )
  }
  if (!props.selectedSpell.available_slot_levels.includes(slotLevel.value)) return false
  if (props.selectedSpell.casting_time_modes?.length && !castingTimeMode.value) return false
  if (props.selectedSpell.target_count && !props.selectedSpell.adjudication && !targetId.value) return false
  if (props.selectedSpell.remove_condition_choices?.length && !removeConditionSelectionValid(
    props.selectedSpell.remove_condition_choices, removeCondition.value, targetId.value, props.targets,
  )) return false
  if (props.selectedSpell.adjudication && props.selectedSpell.required_targets && !declarationLabel.value.trim()) return false
  return true
})

function submitSpell(): void {
  const spell = props.selectedSpell
  if (!spell) return
  const payload = isWishBranch.value
    ? buildFieldWishCastPayload(spell, String(props.spellAction.actor_id || ''), wishState.value)
    : fieldSpellPayload(
        spell, props.spellAction.actor_id, slotLevel.value,
        ritual.value, declarationLabel.value, targetId.value,
        removeCondition.value, castingTimeMode.value,
      )
  if (payload) emit('submit', payload)
}
</script>

<template>
  <div class="space-y-2.5" data-testid="field-spell-form">
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <DfField :label="t('combatSpellLabel')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect :id="id" v-model="spellRef" size="xs" class="rounded-lg">
            <option v-for="row in spellRows" :key="row.spell_ref" :value="row.spell_ref">{{ row.name }} ({{ t('fieldSpellLevelTag', { level: row.level ?? 0 }) }})</option>
          </DfSelect>
        </template>
      </DfField>
      <DfField v-if="selectedSpell?.available_slot_levels.length && !isWishBranch" :label="t('combatSpellSlotLabel')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect
            :id="id"
            size="xs"
            class="rounded-lg font-mono"
            :model-value="slotLevel"
            @update:model-value="slotLevel = Number($event)"
          >
            <option v-for="lvl in selectedSpell.available_slot_levels" :key="lvl" :value="lvl">
              {{ lvl === 0 ? t('combatDecisionSlotFree') : `Lv.${lvl}` }}
            </option>
          </DfSelect>
        </template>
      </DfField>
    </div>
    <FieldSpellText :spell="selectedSpell" />
    <DfField v-if="selectedSpell?.casting_time_modes?.length && !isWishBranch" :label="t('castingTimeModeLabel')" class="space-y-1">
      <template #default="{ id }">
        <DfSelect :id="id" v-model="castingTimeMode" size="xs" class="rounded-lg" data-testid="field-casting-time-mode">
          <option v-for="mode in selectedSpell.casting_time_modes" :key="mode.id" :value="mode.id">
            {{ castingTimeModeLabelKey(mode.id) ? t(castingTimeModeLabelKey(mode.id)) : mode.id }}
          </option>
        </DfSelect>
      </template>
    </DfField>
    <label v-if="selectedSpell?.ritual && !isWishBranch" class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer">
      <DfSwitch v-model="ritual" :disabled="Boolean(selectedSpell.ritual_only)" :label="t('fieldRitualCast')" />
      <span>{{ t('fieldRitualCast') }}</span>
    </label>
    <WishBranchControls
      v-if="isWishBranch && selectedSpell?.branches"
      v-model="wishState"
      context="field"
      :branches="selectedSpell.branches"
      :replicate-options="selectedSpell.replicate_options || []"
      :targets="targets"
      :actor-id="String(spellAction.actor_id || '')"
      :busy="busy"
    />
    <DfField
      v-if="!isWishBranch && selectedSpell?.adjudication && selectedSpell.required_targets"
      :label="t('fieldAdjudicationDeclarations')"
      class="space-y-1"
    >
      <template #default="{ id }">
        <DfInput
          :id="id"
          v-model="declarationLabel"
          :placeholder="t('fieldAdjudicationDeclarationPlaceholder')"
          class="h-8 text-xs"
        />
      </template>
    </DfField>
    <DfField v-if="!isWishBranch && selectedSpell?.target_count && !selectedSpell.adjudication" :label="t('rulesetSelectTarget')" class="space-y-1">
      <template #default="{ id }">
        <DfSelect :id="id" v-model="targetId" size="xs" class="rounded-lg">
          <option value="">{{ t('combatNone') }}</option>
          <option v-for="tg in targets" :key="tg.actor_id" :value="tg.actor_id">{{ tg.name || tg.actor_id }}</option>
        </DfSelect>
      </template>
    </DfField>
    <RemoveConditionSelect
      v-if="!isWishBranch && selectedSpell?.remove_condition_choices?.length"
      v-model="removeCondition"
      :choices="selectedSpell.remove_condition_choices"
      :target-id="targetId"
      :targets="targets"
    />
    <DfButton size="xs" variant="primary" :disabled="!canSubmit" :loading="busy" @click="submitSpell">
      {{ t('rulesetExecuteAction') }}
    </DfButton>
  </div>
</template>
