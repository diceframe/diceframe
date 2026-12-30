<script setup lang="ts">
import { computed, watch } from 'vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'
import RemoveConditionSelect from '../removal/RemoveConditionSelect.vue'
import type {
  WishBranchOption,
  WishBranchState,
} from '@/features/rulesets/dnd2024/wish/wishContract'
import { isWishDuplicate, wishBranchLabelKey } from '@/features/rulesets/dnd2024/wish/wishContract'
import type { RulesetCombatActor, RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  branches: WishBranchOption[]
  replicateOptions?: RulesetCombatSpell[]
  targets?: RulesetCombatActor[]
  actorId?: string
  context?: 'combat' | 'field' | 'item'
  busy?: boolean
}>(), {
  replicateOptions: () => [],
  targets: () => [],
  actorId: '',
  context: 'combat',
  busy: false,
})

const model = defineModel<WishBranchState>({ required: true })
const { t } = useAppLocale()

function patch(part: Partial<WishBranchState>): void {
  model.value = { ...model.value, ...part }
}

const isDuplicate = computed(() => isWishDuplicate(props.branches, model.value.branch))
const replicateSpell = computed(() => (
  props.replicateOptions.find(row => row.spell_ref === model.value.replicateRef)
  || props.replicateOptions[0]
  || null
))
const textRequired = computed(() => (
  props.branches.find(option => option.id === model.value.branch)?.player_text === 'required'
))

function legalTargetsFor(row: RulesetCombatSpell | null): RulesetCombatActor[] {
  const all = props.targets || []
  if (!row) return all.filter(actor => actor.is_dead !== true)
  if (row.mode === 'revive') {
    return all.filter(actor => (
      (actor.side ? actor.side === 'party' : actor.kind === 'player')
      && actor.kind === 'player'
      && actor.is_dead === true
    ))
  }
  const living = all.filter(actor => actor.is_dead !== true)
  if (row.target_scope === 'self') {
    return living.filter(actor => actor.actor_id === props.actorId)
  }
  const side = String(row.target_side || '')
  if (side === 'ally' || side === 'party') {
    return living.filter(actor => (actor.side ? actor.side === 'party' : actor.kind === 'player'))
  }
  if (side === 'enemy') {
    return living.filter(actor => (actor.side ? actor.side !== 'party' : actor.kind !== 'player'))
  }
  return living
}

const legalReplicateTargets = computed<RulesetCombatActor[]>(() => legalTargetsFor(replicateSpell.value))

// Merge all default derivations into one emit so immediate watchers never
// overwrite each other with stale props.modelValue snapshots.
let lastBranch = model.value.branch
let lastReplicateRef = model.value.replicateRef

watch(() => [
  props.branches, props.replicateOptions, props.targets, props.actorId,
  model.value.branch, model.value.replicateRef,
] as const, () => {
  const next: WishBranchState = { ...model.value }
  if (!props.branches.some(option => option.id === next.branch)) {
    next.branch = props.branches[0]?.id || ''
  }
  if (!props.replicateOptions.some(row => row.spell_ref === next.replicateRef)) {
    next.replicateRef = props.replicateOptions[0]?.spell_ref || ''
  }
  const row = props.replicateOptions.find(item => item.spell_ref === next.replicateRef) || null
  const branchChanged = next.branch !== lastBranch
  const spellChanged = next.replicateRef !== lastReplicateRef
  if (branchChanged) {
    next.targetId = row?.target_scope === 'self' ? (props.actorId || '') : ''
    next.declarationLabel = ''
    next.removeCondition = ''
  }
  if (spellChanged) {
    next.declarationLabel = ''
    next.resistType = row?.resist_choice?.[0] || ''
    next.damageType = row?.damage_type_choice?.[0] || ''
    next.removeCondition = ''
  } else {
    if (row?.damage_type_choice?.length && !row.damage_type_choice.includes(next.damageType)) {
      next.damageType = row.damage_type_choice[0] || ''
    } else if (!row?.damage_type_choice?.length && next.damageType) {
      next.damageType = ''
    }
    if (row?.resist_choice?.length && !row.resist_choice.includes(next.resistType)) {
      next.resistType = row.resist_choice[0] || ''
    } else if (!row?.resist_choice?.length && next.resistType) {
      next.resistType = ''
    }
    if (row?.remove_condition_choices?.length) {
      if (next.removeCondition && !row.remove_condition_choices.includes(next.removeCondition)) {
        next.removeCondition = ''
      }
    } else if (next.removeCondition) {
      next.removeCondition = ''
    }
  }
  if (row?.target_scope === 'self') {
    next.targetId = props.actorId || ''
  } else if ((props.targets || []).length && next.targetId && !legalTargetsFor(row).some(a => a.actor_id === next.targetId)) {
    next.targetId = ''
  }
  lastBranch = next.branch
  lastReplicateRef = next.replicateRef
  if (next !== model.value && Object.keys(next).some(key => (
    next[key as keyof WishBranchState] !== model.value[key as keyof WishBranchState]
  ))) {
    model.value = next
  }
}, { immediate: true, deep: true })

function branchOptionLabel(option: WishBranchOption): string {
  const key = wishBranchLabelKey(option.id)
  return key ? t(key) : option.id
}
</script>

<template>
  <div class="space-y-2.5" data-testid="wish-branch-controls">
    <DfField :label="t('wishBranchLabel')" class="space-y-1">
      <template #default="{ id }">
        <DfSelect
          :id="id"
          size="xs"
          class="rounded-lg"
          :model-value="model.branch"
          :disabled="busy"
          data-testid="wish-branch-select"
          @update:model-value="patch({ branch: String($event) })"
        >
          <option v-for="option in branches" :key="option.id" :value="option.id">
            {{ branchOptionLabel(option) }}
          </option>
        </DfSelect>
      </template>
    </DfField>

    <template v-if="isDuplicate">
      <DfField :label="t('wishReplicateSpellLabel')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect
            :id="id"
            size="xs"
            class="rounded-lg"
            :model-value="model.replicateRef"
            :disabled="busy"
            data-testid="wish-replicate-spell-select"
            @update:model-value="patch({ replicateRef: String($event) })"
          >
            <option v-for="row in replicateOptions" :key="row.spell_ref" :value="row.spell_ref">
              {{ row.name }} (Lv.{{ row.level ?? 0 }})
            </option>
          </DfSelect>
        </template>
      </DfField>

      <DfField
        v-if="context !== 'combat' && replicateSpell && replicateSpell.mode !== 'adjudication' && replicateSpell.target_scope !== 'self'"
        :label="t('wishReplicateTargetLabel')"
        class="space-y-1"
      >
        <template #default="{ id }">
          <DfSelect
            :id="id"
            size="xs"
            class="rounded-lg"
            :model-value="model.targetId"
            data-testid="wish-replicate-target-select"
            @update:model-value="patch({ targetId: String($event) })"
          >
            <option value="">{{ t('combatNone') }}</option>
            <option v-for="tg in legalReplicateTargets" :key="tg.actor_id" :value="tg.actor_id">
              {{ tg.name || tg.actor_id }}
            </option>
          </DfSelect>
        </template>
      </DfField>

      <RemoveConditionSelect
        v-if="context !== 'combat' && replicateSpell?.remove_condition_choices?.length"
        :model-value="model.removeCondition"
        :choices="replicateSpell.remove_condition_choices"
        :target-id="replicateSpell.target_scope === 'self' ? actorId : model.targetId"
        :targets="targets"
        @update:model-value="patch({ removeCondition: String($event) })"
      />

      <DfField
        v-if="replicateSpell?.mode === 'adjudication' && replicateSpell.required_targets"
        :label="t('fieldAdjudicationDeclarations')"
        class="space-y-1"
      >
        <template #default="{ id }">
          <DfInput
            :id="id"
            :model-value="model.declarationLabel"
            class="h-8 text-xs"
            data-testid="wish-replicate-declaration"
            @update:model-value="patch({ declarationLabel: String($event) })"
          />
        </template>
      </DfField>

      <div v-if="replicateSpell?.resist_choice?.length || replicateSpell?.damage_type_choice?.length" class="flex flex-wrap items-center gap-3 text-xs text-[var(--text-secondary)]">
        <div v-if="replicateSpell?.damage_type_choice?.length" class="inline-flex items-center gap-1.5">
          <span>{{ t('wishReplicateDamageTypeLabel') }}</span>
          <div class="w-32 shrink-0">
            <DfSelect
              size="xs"
              class="h-7 rounded pl-2 text-xs"
              data-testid="wish-damage-type-select"
              :model-value="model.damageType"
              @update:model-value="patch({ damageType: String($event) })"
            >
              <option v-for="dt in replicateSpell.damage_type_choice" :key="dt" :value="dt">{{ dt }}</option>
            </DfSelect>
          </div>
        </div>
        <div v-if="replicateSpell?.resist_choice?.length" class="inline-flex items-center gap-1.5">
          <span>{{ t('combatSpellResistType') }}</span>
          <div class="w-32 shrink-0">
            <DfSelect
              size="xs"
              class="h-7 rounded pl-2 text-xs"
              :model-value="model.resistType"
              @update:model-value="patch({ resistType: String($event) })"
            >
              <option v-for="rt in replicateSpell.resist_choice" :key="rt" :value="rt">{{ rt }}</option>
            </DfSelect>
          </div>
        </div>
      </div>
    </template>

    <template v-else>
      <DfField :label="t('wishTextLabel')" class="space-y-1">
        <template #default="{ id }">
          <DfTextarea
            :id="id"
            :model-value="model.wishText"
            :rows="3"
            :placeholder="t('wishTextPlaceholder')"
            :disabled="busy"
            data-testid="wish-text-input"
            @update:model-value="patch({ wishText: String($event) })"
          />
        </template>
      </DfField>
      <p
        v-if="textRequired && !model.wishText.trim()"
        class="text-[11px] text-[var(--danger)]"
        data-testid="wish-text-required"
      >
        {{ t('wishTextRequired') }}
      </p>
    </template>
  </div>
</template>
