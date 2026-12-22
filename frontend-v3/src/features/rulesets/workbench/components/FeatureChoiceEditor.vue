<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import type { WorkbenchDraft } from '../draft'
import { formatWorkbenchIssue } from '../errors'
import {
  featureBindOptions,
  featurePicks,
  featureRecord,
  featureReplaceSelection,
  featureReplaceState,
  setFeatureReplace,
  toggleFeatureOption,
  type FeatureBindOption,
  type FeaturePick,
  type FeatureReplaceOption,
} from '../advancementFeatures'
import type { CharacterWorkbench } from '../workbenchTypes'
import type { PlanOption, Requirement } from '../types.gen'

const props = defineProps<{
  workbench: CharacterWorkbench
  requirement: Requirement
}>()

const emit = defineEmits<{
  'inspect-option': [option: PlanOption]
}>()

const { t } = useAppLocale()

const draft = computed(() => props.workbench.draft.value)
const payload = computed<Record<string, unknown>>(() => props.requirement.payload ?? {})
const options = computed<PlanOption[]>(() => (
  Array.isArray(props.requirement.options) ? props.requirement.options : []
))
const record = computed(() => featureRecord(props.requirement, draft.value))
const picks = computed(() => featurePicks(record.value))
const requiredCount = computed(() => {
  const count = payload.value.count
  if (typeof count === 'number' && Number.isInteger(count)) return count
  return props.requirement.min_selections ?? 0
})
const atMax = computed(() => picks.value.length >= requiredCount.value)
const totalPicks = computed(() => {
  const total = payload.value.total
  return typeof total === 'number' && Number.isInteger(total) ? total : null
})
const owned = computed(() => {
  const value = payload.value.owned
  return typeof value === 'number' && Number.isInteger(value) ? value : 0
})
const shortfall = computed(() => {
  const value = payload.value.shortfall
  return typeof value === 'number' && Number.isInteger(value) && value > 0 ? value : 0
})
const pendingBind = ref('')

const replace = computed(() => featureReplaceState(props.requirement))
const hasReplace = computed(() => replace.value.drop_options.length > 0 && replace.value.add_options.length > 0)
const storedReplace = computed(() => featureReplaceSelection(draft.value))
const storedHasValue = computed(() => Boolean(storedReplace.value.drop || storedReplace.value.add))
const dropKey = ref('')
const addKey = ref('')
const addBind = ref('')
const replaceBindOptions = ref<FeatureBindOption[]>([])

function encodePick(pick: FeaturePick): string {
  return JSON.stringify([pick.ref, pick.object_ref])
}

function decodePick(value: string | number): FeaturePick | null {
  if (typeof value !== 'string' || !value) return null
  try {
    const parsed: unknown = JSON.parse(value)
    if (!Array.isArray(parsed) || parsed.length < 1) return null
    const ref = typeof parsed[0] === 'string' ? parsed[0] : ''
    const objectRef = typeof parsed[1] === 'string' ? parsed[1] : ''
    return ref ? { ref, object_ref: objectRef } : null
  } catch {
    return null
  }
}

function replaceLabel(row: FeatureReplaceOption): string {
  return row.binding_name ? `${row.name} · ${row.binding_name}` : row.name
}

const dropSelectOptions = computed(() => [
  { value: '', label: t('workbenchAdvancement.replaceDrop') },
  ...replace.value.drop_options.map((row) => ({
    value: encodePick({ ref: row.ref, object_ref: row.object_ref }),
    label: replaceLabel(row),
  })),
])

const addSelectOptions = computed(() => [
  { value: '', label: t('workbenchAdvancement.replaceAdd') },
  ...replace.value.add_options.map((row) => ({
    value: encodePick({ ref: row.ref, object_ref: row.object_ref }),
    label: replaceLabel(row),
  })),
])

const addBindOptions = computed(() => [
  { value: '', label: t('workbenchAdvancement.featureBindPlaceholder') },
  ...replaceBindOptions.value.map((row) => ({
    value: row.value,
    label: `${row.name}${row.available ? '' : ` · ${t('workbenchPicker.unavailable')}`}`,
    disabled: !row.available,
  })),
])

function syncReplaceFromDraft(draftValue: WorkbenchDraft): void {
  const sel = featureReplaceSelection(draftValue)
  if (!sel.drop || !sel.add) return
  dropKey.value = encodePick(sel.drop)
  addKey.value = encodePick(sel.add)
  const ref = sel.add.ref
  const option = options.value.find((row) => row.ref === ref)
  const binds = option ? featureBindOptions(option) : []
  replaceBindOptions.value = binds
  addBind.value = binds.length > 0 ? sel.add.object_ref : ''
}

function resetReplaceLocal(): void {
  dropKey.value = ''
  addKey.value = ''
  addBind.value = ''
  replaceBindOptions.value = []
}

const storedReplaceDrop = computed(() => (
  storedReplace.value.drop ? encodePick(storedReplace.value.drop) : ''
))
const storedReplaceAdd = computed(() => (
  storedReplace.value.add ? encodePick(storedReplace.value.add) : ''
))

watch(
  [storedReplaceDrop, storedReplaceAdd],
  ([drop, add], previous) => {
    if (drop && add) {
      syncReplaceFromDraft(draft.value)
      return
    }
    if (previous?.[0] && previous[1] && dropKey.value && addKey.value) resetReplaceLocal()
  },
  { immediate: true },
)

function write(next: Record<string, unknown> | null): void {
  if (!next) return
  const changed = props.workbench.setDraftField('choices', next)
  if (changed) props.workbench.followRequirement(props.requirement)
}

function optionOf(refValue: string): PlanOption | null {
  return options.value.find((row) => row.ref === refValue) ?? null
}

function isPicked(option: PlanOption): boolean {
  return picks.value.some((pick) => pick.ref === option.ref)
}

function optionDisabled(option: PlanOption): boolean {
  if (option.available === false) return true
  if (isPicked(option)) return false
  return atMax.value
}

function bindOptionsOf(option: PlanOption): FeatureBindOption[] {
  return featureBindOptions(option)
}

function unavailableText(option: PlanOption): string {
  const first = option.unavailable_reasons?.[0]
  return first ? formatWorkbenchIssue(t, first) : t('workbenchPicker.unavailable')
}

function onOptionClick(option: PlanOption): void {
  if (optionDisabled(option)) return
  const binds = bindOptionsOf(option)
  if (binds.length > 0) {
    pendingBind.value = pendingBind.value === option.ref ? '' : option.ref
    return
  }
  write(toggleFeatureOption(props.requirement, draft.value, option.ref))
}

function bindSelectOptions(option: PlanOption): Array<{ value: string; label: string; disabled?: boolean }> {
  const binds = bindOptionsOf(option)
  return [
    { value: '', label: t('workbenchAdvancement.featureBindPlaceholder') },
    ...binds.map((row) => ({
      value: row.value,
      label: `${row.name}${row.available ? '' : ` · ${t('workbenchPicker.unavailable')}`}`,
      disabled: !row.available,
    })),
  ]
}

function bindUnavailableReasons(option: PlanOption): string[] {
  const out: string[] = []
  for (const row of bindOptionsOf(option)) {
    if (row.available) continue
    const first = row.unavailable_reasons[0]
    out.push(first ? formatWorkbenchIssue(t, first) : t('workbenchPicker.unavailable'))
  }
  return out
}

function onBindSelect(option: PlanOption, value: string | number): void {
  const objectRef = typeof value === 'string' ? value : String(value)
  if (!objectRef) return
  const next = toggleFeatureOption(props.requirement, draft.value, option.ref, objectRef)
  if (!next) return
  write(next)
  pendingBind.value = ''
}

function removePick(pick: FeaturePick): void {
  write(toggleFeatureOption(props.requirement, draft.value, pick.ref, pick.object_ref))
}

function pickLabel(pick: FeaturePick): string {
  const option = optionOf(pick.ref)
  const base = option?.name ?? pick.ref
  if (!pick.object_ref) return base
  const bind = option ? bindOptionsOf(option).find((row) => row.value === pick.object_ref) : null
  return bind ? `${base} · ${bind.name}` : `${base} · ${pick.object_ref}`
}

function onDropChange(value: string | number): void {
  dropKey.value = typeof value === 'string' ? value : String(value)
  addBind.value = ''
  const addPick = decodePick(addKey.value)
  const option = addPick ? optionOf(addPick.ref) : null
  replaceBindOptions.value = option ? bindOptionsOf(option) : []
  applyReplace()
}

function onAddChange(value: string | number): void {
  addKey.value = typeof value === 'string' ? value : String(value)
  addBind.value = ''
  const addPick = decodePick(addKey.value)
  const option = addPick ? optionOf(addPick.ref) : null
  replaceBindOptions.value = option ? bindOptionsOf(option) : []
  applyReplace()
}

function onAddBindChange(value: string | number): void {
  addBind.value = typeof value === 'string' ? value : String(value)
  applyReplace()
}

function applyReplace(): void {
  const drop = decodePick(dropKey.value)
  const rawAdd = decodePick(addKey.value)
  let add: FeaturePick | null = null
  if (rawAdd) {
    if (replaceBindOptions.value.length > 0) {
      if (addBind.value) add = { ref: rawAdd.ref, object_ref: addBind.value }
    } else {
      add = { ref: rawAdd.ref, object_ref: rawAdd.object_ref }
    }
  }
  if (drop && add) {
    const next = setFeatureReplace(props.requirement, draft.value, { drop, add })
    write(next)
    return
  }
  if (storedHasValue.value) {
    write(setFeatureReplace(props.requirement, draft.value, { drop: null, add: null }))
  }
}

function clearReplace(): void {
  resetReplaceLocal()
  if (storedHasValue.value) {
    write(setFeatureReplace(props.requirement, draft.value, { drop: null, add: null }))
  }
}
</script>

<template>
  <div data-testid="feature-choice-editor" class="space-y-3">
    <div v-if="totalPicks !== null" class="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-muted)]">
      <span data-testid="feature-owned">{{ t('workbenchAdvancement.featureOwned', { owned, total: totalPicks }) }}</span>
      <span data-testid="feature-pool-new">{{ t('workbenchAdvancement.featurePoolNew', { count: picks.length }) }}</span>
      <span v-if="shortfall > 0" data-testid="feature-shortfall" class="text-[var(--accent-strong)]">
        {{ t('workbenchAdvancement.featurePoolShortfall', { count: shortfall }) }}
      </span>
    </div>

    <div class="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-muted)]">
      <span data-testid="feature-pick-count">{{ t('workbenchAdvancement.featurePickCount', { count: picks.length, total: requiredCount }) }}</span>
      <span v-if="atMax" data-testid="feature-at-max">{{ t('workbenchPicker.atMax', { max: requiredCount }) }}</span>
    </div>

    <ul v-if="picks.length > 0" data-testid="feature-selected" class="space-y-1">
      <li v-for="pick in picks" :key="`${pick.ref}|${pick.object_ref}`" class="flex items-center justify-between gap-2">
        <span class="text-xs text-[var(--text-primary)]">{{ pickLabel(pick) }}</span>
        <DfButton variant="ghost" size="xs" :data-testid="`feature-pick-remove-${pick.ref}`" @click="removePick(pick)">
          {{ t('clear') }}
        </DfButton>
      </li>
    </ul>

    <ul class="space-y-1.5">
      <li
        v-for="option in options"
        :key="option.ref"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-1.5"
      >
        <div class="flex items-start gap-1.5">
          <button
            type="button"
            role="checkbox"
            :aria-checked="isPicked(option) ? 'true' : 'false'"
            :disabled="optionDisabled(option)"
            :data-testid="`feature-option-${option.ref}`"
            class="min-w-0 flex-1 rounded-lg px-2 py-1 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)] disabled:cursor-not-allowed disabled:opacity-50"
            :class="isPicked(option) ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--bg-hover)]'"
            @click="onOptionClick(option)"
          >
            <span class="text-xs font-medium text-[var(--text-primary)]">{{ option.name }}</span>
            <span v-if="option.available === false" :data-testid="`feature-unavailable-${option.ref}`" class="mt-1 block text-[11px] text-[var(--text-muted)]">
              {{ unavailableText(option) }}
            </span>
          </button>
          <DfButton
            variant="ghost"
            size="xs"
            :data-testid="`feature-inspect-${option.ref}`"
            @click="emit('inspect-option', option)"
          >
            {{ t('workbenchPicker.inspect') }}
          </DfButton>
        </div>

        <div
          v-if="pendingBind === option.ref && bindOptionsOf(option).length > 0"
          class="mt-1.5 space-y-1"
        >
          <p class="text-[11px] text-[var(--text-muted)]">{{ t('workbenchAdvancement.featureBindLabel') }}</p>
          <div :data-testid="`feature-bind-${option.ref}`">
            <DfSelect
              model-value=""
              :aria-label="t('workbenchAdvancement.featureBindLabel')"
              :options="bindSelectOptions(option)"
              @update:model-value="(value) => onBindSelect(option, value)"
            />
          </div>
          <ul v-if="bindUnavailableReasons(option).length > 0" class="space-y-0.5">
            <li
              v-for="(reason, index) in bindUnavailableReasons(option)"
              :key="index"
              :data-testid="`feature-bind-reason-${option.ref}`"
              class="text-[11px] text-[var(--text-muted)]"
            >
              {{ reason }}
            </li>
          </ul>
        </div>
      </li>
    </ul>

    <section v-if="hasReplace" data-testid="feature-replace" class="space-y-2 rounded-xl border border-[var(--border-subtle)] p-2">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-medium text-[var(--text-secondary)]">{{ t('workbenchAdvancement.replaceTitle') }}</h4>
        <DfButton
          variant="ghost"
          size="xs"
          data-testid="feature-replace-clear"
          @click="clearReplace"
        >
          {{ t('workbenchAdvancement.replaceClear') }}
        </DfButton>
      </div>
      <div class="grid grid-cols-[1fr_1fr] gap-2">
        <div data-testid="feature-replace-drop">
          <DfSelect
            :model-value="dropKey"
            :aria-label="t('workbenchAdvancement.replaceDrop')"
            :options="dropSelectOptions"
            @update:model-value="onDropChange"
          />
        </div>
        <div data-testid="feature-replace-add">
          <DfSelect
            :model-value="addKey"
            :aria-label="t('workbenchAdvancement.replaceAdd')"
            :options="addSelectOptions"
            @update:model-value="onAddChange"
          />
        </div>
      </div>
      <div v-if="replaceBindOptions.length > 0" data-testid="feature-replace-bind" class="space-y-1">
        <p class="text-[11px] text-[var(--text-muted)]">{{ t('workbenchAdvancement.featureBindLabel') }}</p>
        <DfSelect
          :model-value="addBind"
          :aria-label="t('workbenchAdvancement.featureBindLabel')"
          :options="addBindOptions"
          @update:model-value="onAddBindChange"
        />
      </div>
    </section>
  </div>
</template>
