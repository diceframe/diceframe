<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { formatWorkbenchIssue } from '../errors'
import { isRequirementExpanded } from '../uiState'
import {
  abilityIncreaseProfile,
  advancementRequirementStatus,
  choiceKeyOf,
  hpState,
  metamagicReplaceState,
  readChoices,
  requirementKindOf,
  selectFeatChoices,
  selectSingleChoices,
  setChoiceList,
  setHpMethod,
  setHpRoll,
  setMetamagicReplace,
  singleValue,
} from '../advancementView'
import AbilityIncreaseEditor from './AbilityIncreaseEditor.vue'
import AdvancementSpellEditor from './AdvancementSpellEditor.vue'
import FeatureChoiceEditor from './FeatureChoiceEditor.vue'
import OptionPicker from './OptionPicker.vue'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { PlanOption, Requirement } from '../types.gen'

defineOptions({ inheritAttrs: false })

const props = defineProps<{
  workbench: CharacterWorkbench
  requirement: Requirement
}>()

const emit = defineEmits<{
  'inspect-option': [option: PlanOption]
}>()

const { t } = useAppLocale()

const draft = computed(() => props.workbench.draft.value)
const ui = computed(() => props.workbench.ui.value)
const requirements = computed<Requirement[]>(() => props.workbench.plan.value?.requirements ?? [])
const options = computed<PlanOption[]>(() => (
  Array.isArray(props.requirement.options) ? props.requirement.options : []
))
const payload = computed<Record<string, unknown>>(() => props.requirement.payload ?? {})
const kind = computed(() => requirementKindOf(props.requirement))
const expanded = computed(() => isRequirementExpanded(props.requirement, ui.value))
const status = computed(() => advancementRequirementStatus(
  props.requirement,
  requirements.value,
  draft.value,
  props.workbench.issues.value,
))

const requiredLabel = computed(() => (
  props.requirement.required === false ? t('workbenchWorkspace.optional') : t('workbenchWorkspace.required')
))
const statusText = computed(() => {
  const current = status.value
  const first = current.issues.find((issue) => (issue.severity ?? 'error') !== 'info') ?? current.issues[0]
  if ((current.state === 'error' || current.state === 'warning') && first) {
    return formatWorkbenchIssue(t, first)
  }
  return current.state === 'complete' ? t('workbenchWorkspace.complete') : t('workbenchWorkspace.incomplete')
})

const singleSelected = computed(() => {
  const value = singleValue(props.requirement, draft.value)
  return value ? [value] : []
})
const asiProfile = computed(() => abilityIncreaseProfile(requirements.value, draft.value))
const asiRequirement = computed<Requirement | null>(() => (
  requirements.value.find((row) => requirementKindOf(row) === 'asi') ?? null
))

const listKey = computed(() => {
  if (kind.value === 'metamagic') return choiceKeyOf(props.requirement) || 'metamagic_option_ids'
  if (kind.value === 'known_forms') return choiceKeyOf(props.requirement) || 'known_form_refs'
  return ''
})
const listSelected = computed<string[]>(() => {
  const raw = readChoices(draft.value)[listKey.value]
  if (!Array.isArray(raw)) return []
  return raw.filter((item): item is string => typeof item === 'string' && item.length > 0)
})
const listMax = computed<number | null>(() => {
  const count = payload.value.count
  if (typeof count === 'number' && Number.isInteger(count)) return count
  return props.requirement.min_selections ?? null
})

const storedReplace = computed(() => metamagicReplaceState(draft.value))
const replaceLocal = ref(metamagicReplaceState(draft.value))
watch(
  () => [storedReplace.value.drop, storedReplace.value.add] as const,
  ([drop, add]) => {
    if (drop || add) {
      replaceLocal.value = { drop, add }
      return
    }
    if (replaceLocal.value.drop && replaceLocal.value.add) {
      replaceLocal.value = { drop: '', add: '' }
    }
  },
  { immediate: true },
)
const knownOptions = computed(() => {
  const raw = payload.value.known_options
  if (!Array.isArray(raw)) return []
  const out: Array<{ value: string; label: string }> = []
  for (const row of raw) {
    if (typeof row !== 'object' || row === null) continue
    const record = row as Record<string, unknown>
    const value = typeof record.value === 'string' ? record.value : ''
    if (!value) continue
    out.push({ value, label: typeof record.name === 'string' && record.name ? record.name : value })
  }
  return out
})
const metamagicAddOptions = computed(() => options.value.map((option) => ({
  value: option.ref,
  label: option.name,
})))

const hp = computed(() => hpState(props.requirement, draft.value))
const hpNames = computed<Record<string, string>>(() => {
  const names: Record<string, string> = {}
  for (const option of options.value) names[option.ref] = option.name
  return names
})
const rollInput = ref('')
const rollInvalid = ref(false)

watch(
  () => hp.value.roll,
  (value) => {
    if (rollInvalid.value) return
    rollInput.value = value === null ? '' : String(value)
  },
  { immediate: true },
)

function writeChoices(next: Record<string, unknown> | null): void {
  if (!next) return
  const changed = props.workbench.setDraftField('choices', next)
  if (changed) props.workbench.followRequirement(props.requirement)
}

function onSingleSelect(nextRefs: string[]): void {
  const ref = nextRefs[0] ?? ''
  if (!ref || ref === singleSelected.value[0]) return
  const key = choiceKeyOf(props.requirement)
  const asi = asiRequirement.value
  const choices = (asi && (key === 'feat_ref' || key === 'epic_boon_ref'))
    ? selectFeatChoices(props.requirement, asi, draft.value, ref)
    : selectSingleChoices(props.requirement, draft.value, ref)
  writeChoices(choices)
}

function onListSelect(nextRefs: string[]): void {
  if (!listKey.value) return
  writeChoices(setChoiceList(draft.value, listKey.value, nextRefs))
}

function crLabel(option: PlanOption): string {
  const cr = option.facts?.cr
  if (typeof cr !== 'string' && typeof cr !== 'number') return ''
  return String(cr)
}

function applyMetamagicReplace(): void {
  const { drop, add } = replaceLocal.value
  if (drop && add) {
    writeChoices(setMetamagicReplace(draft.value, drop, add))
    return
  }
  if (storedReplace.value.drop || storedReplace.value.add) {
    writeChoices(setMetamagicReplace(draft.value, '', ''))
  }
}

function onReplaceDrop(value: string | number): void {
  const drop = typeof value === 'string' ? value : String(value)
  replaceLocal.value = { drop, add: replaceLocal.value.add }
  applyMetamagicReplace()
}

function onReplaceAdd(value: string | number): void {
  const add = typeof value === 'string' ? value : String(value)
  replaceLocal.value = { drop: replaceLocal.value.drop, add }
  applyMetamagicReplace()
}

function onHpMethod(method: 'fixed' | 'rolled'): void {
  if (hp.value.method === method) return
  rollInvalid.value = false
  rollInput.value = method === 'rolled' && hp.value.roll !== null ? String(hp.value.roll) : ''
  writeChoices(setHpMethod(props.requirement, draft.value, method))
}

function onRollInput(value: string | number): void {
  const text = String(value).trim()
  rollInput.value = text
  const validInt = /^\d+$/.test(text) ? Number(text) : null
  if (validInt !== null && validInt >= hp.value.minRoll && validInt <= hp.value.hitDie) {
    rollInvalid.value = false
    if (hp.value.roll !== validInt) writeChoices(setHpRoll(props.requirement, draft.value, validInt))
    return
  }
  rollInvalid.value = true
  if (hp.value.roll !== null) writeChoices(setHpRoll(props.requirement, draft.value, null))
}
</script>

<template>
  <section
    v-bind="$attrs"
    :data-testid="`req-block-${requirement.id}`"
    :data-state="status.state"
    :data-expanded="expanded ? 'true' : 'false'"
    tabindex="-1"
    class="space-y-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 outline-none focus-visible:border-[var(--accent-border)]"
  >
    <header class="space-y-1">
      <div class="flex flex-wrap items-center gap-2">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ requirement.title }}</h3>
        <span data-testid="req-required" class="rounded-md border border-[var(--border-subtle)] px-1.5 py-0.5 text-[11px] text-[var(--text-muted)]">{{ requiredLabel }}</span>
        <span
          :data-testid="`req-status-${requirement.id}`"
          :data-state="status.state"
          class="text-[11px] text-[var(--text-muted)]"
        >
          {{ statusText }}
        </span>
        <DfButton
          variant="ghost"
          size="xs"
          :data-testid="`req-toggle-${requirement.id}`"
          :aria-expanded="expanded ? 'true' : 'false'"
          :aria-controls="`req-details-${requirement.id}`"
          @click="workbench.toggleOverride(requirement.id, !expanded)"
        >
          {{ expanded ? t('workbenchPicker.collapseToRecommended') : t('workbenchPicker.expandAll', { count: options.length }) }}
        </DfButton>
      </div>
      <div
        v-show="expanded"
        :id="`req-details-${requirement.id}`"
        :data-testid="`req-details-${requirement.id}`"
        class="space-y-1"
      >
        <p v-if="requirement.description" class="text-xs text-[var(--text-secondary)]">{{ requirement.description }}</p>
        <p v-if="requirement.guidance" class="text-xs text-[var(--text-muted)]">{{ requirement.guidance }}</p>
      </div>
    </header>

    <OptionPicker
      v-if="kind === 'single'"
      :options="options"
      :model-value="singleSelected"
      :multiple="false"
      :allow-clear="false"
      searchable
      @update:model-value="onSingleSelect"
      @inspect="(option) => emit('inspect-option', option)"
    />

    <template v-else-if="kind === 'asi'">
      <AbilityIncreaseEditor
        v-if="asiProfile"
        :workbench="workbench"
        :requirement="requirement"
        :profile="asiProfile"
      />
      <p v-else data-testid="asi-none" class="text-xs text-[var(--text-muted)]">
        {{ t('workbenchAdvancement.asiHint') }}
      </p>
    </template>

    <AdvancementSpellEditor
      v-else-if="kind === 'spell'"
      :workbench="workbench"
      :requirement="requirement"
      @inspect-option="(option) => emit('inspect-option', option)"
    />

    <FeatureChoiceEditor
      v-else-if="kind === 'feature'"
      :workbench="workbench"
      :requirement="requirement"
      @inspect-option="(option) => emit('inspect-option', option)"
    />

    <OptionPicker
      v-else-if="kind === 'metamagic' || kind === 'known_forms'"
      :options="options"
      :model-value="listSelected"
      multiple
      :max="listMax"
      searchable
      @update:model-value="onListSelect"
      @inspect="(option) => emit('inspect-option', option)"
    >
      <template #option-meta="{ option }">
        <span
          v-if="kind === 'known_forms' && crLabel(option)"
          class="mt-1 block text-[11px] text-[var(--text-muted)]"
        >
          CR {{ crLabel(option) }}
        </span>
      </template>
    </OptionPicker>

    <div v-else-if="kind === 'metamagic_replace'" class="grid grid-cols-[1fr_1fr] gap-2">
      <div data-testid="metamagic-replace-drop">
        <DfSelect
          :model-value="replaceLocal.drop"
          :aria-label="t('workbenchAdvancement.replaceDrop')"
          :options="knownOptions"
          @update:model-value="onReplaceDrop"
        />
      </div>
      <div data-testid="metamagic-replace-add">
        <DfSelect
          :model-value="replaceLocal.add"
          :aria-label="t('workbenchAdvancement.replaceAdd')"
          :options="metamagicAddOptions"
          @update:model-value="onReplaceAdd"
        />
      </div>
    </div>

    <div v-else-if="kind === 'hp'" data-testid="hp-editor" class="space-y-2">
      <div class="flex flex-wrap items-center gap-2">
        <DfButton
          variant="outline"
          size="xs"
          data-testid="hp-method-fixed"
          :class="hp.method === 'fixed' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : ''"
          @click="onHpMethod('fixed')"
        >
          {{ hpNames.fixed ?? 'fixed' }}
        </DfButton>
        <DfButton
          variant="outline"
          size="xs"
          data-testid="hp-method-rolled"
          :class="hp.method === 'rolled' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : ''"
          @click="onHpMethod('rolled')"
        >
          {{ hpNames.rolled ?? 'rolled' }}
        </DfButton>
      </div>
      <p v-if="hp.method === 'fixed'" data-testid="hp-fixed-value" class="text-xs text-[var(--text-secondary)]">
        {{ t('workbenchAdvancement.hpFixedValue', { value: hp.fixedHp ?? 0 }) }}
      </p>
      <div v-else class="space-y-1">
        <DfInput
          type="number"
          data-testid="hp-roll"
          :model-value="rollInput"
          :aria-label="t('workbenchAdvancement.hpRollLabel', { max: hp.hitDie })"
          :placeholder="t('workbenchAdvancement.hpRollLabel', { max: hp.hitDie })"
          @update:model-value="onRollInput"
        />
        <p v-if="rollInvalid" data-testid="hp-roll-invalid" class="text-xs text-[var(--accent-strong)]">
          {{ t('workbenchAdvancement.hpRollInvalid', { max: hp.hitDie }) }}
        </p>
      </div>
    </div>

    <p v-else data-testid="req-unsupported" class="text-xs text-[var(--text-muted)]">
      {{ t('workbenchAdvancement.unsupported') }}
    </p>
  </section>
</template>
