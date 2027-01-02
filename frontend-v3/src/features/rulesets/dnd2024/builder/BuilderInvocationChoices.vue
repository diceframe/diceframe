<script setup lang="ts">
import { ref } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { BuilderChoiceSlot, BuilderInvocationOption } from './builderTypes'

defineProps<{ slots: BuilderChoiceSlot[] }>()
const choices = defineModel<unknown>('choices')
const { t } = useAppLocale()
const invocationBindDraft = ref<Record<string, string>>({})

type InvEntry = { owner: string; feature_id: string; choice_id: string; selected_refs: Array<string | { ref: string; object_ref: string }> }
function currentFeatureChoices(): InvEntry[] {
  return Array.isArray(choices.value) ? (choices.value as InvEntry[]) : []
}

function slotKey(slot: BuilderChoiceSlot): string {
  return slot.id || `${slot.owner}:${slot.feature_id}:${slot.choice_id}`
}

function unavailableReasonOf(opt: BuilderInvocationOption): string {
  if (opt.available !== false) return ''
  const labels = (opt.unavailable_reasons || [])
    .map((reason) => {
      const suffix = reason.replace(/(^|_)([a-z])/g, (_m, _p, c: string) => c.toUpperCase())
      const key = `builderChoiceUnavailable${suffix}`
      const translated = t(key)
      return translated === key ? '' : translated
    })
    .filter(Boolean)
  return labels.length ? labels.join(' · ') : t('builderChoiceUnavailableGeneric')
}

function slotSelections(slot: BuilderChoiceSlot): Array<string | { ref: string; object_ref: string }> {
  const found = currentFeatureChoices().find(
    r => r.owner === slot.owner && r.feature_id === slot.feature_id && r.choice_id === slot.choice_id,
  )
  return found?.selected_refs || []
}

function isInvSelected(slot: BuilderChoiceSlot, opt: BuilderInvocationOption): boolean {
  return slotSelections(slot).some(item => (typeof item === 'string' ? item : item.ref) === opt.value)
}

function savedInvBindOf(slot: BuilderChoiceSlot, opt: BuilderInvocationOption): string {
  const item = slotSelections(slot).find(entry => typeof entry !== 'string' && entry.ref === opt.value)
  return item && typeof item !== 'string' ? String(item.object_ref || '') : ''
}

function invBindOf(slot: BuilderChoiceSlot, opt: BuilderInvocationOption): string {
  return savedInvBindOf(slot, opt)
    || invocationBindDraft.value[opt.value]
    || String(opt.bind_options?.find(b => b.available !== false)?.value || '')
}

function writeSlotSelections(slot: BuilderChoiceSlot, nextSel: Array<string | { ref: string; object_ref: string }>) {
  const others = currentFeatureChoices().filter(
    r => !(r.owner === slot.owner && r.feature_id === slot.feature_id && r.choice_id === slot.choice_id),
  )
  const merged = nextSel.length
    ? [...others, { owner: slot.owner, feature_id: slot.feature_id, choice_id: slot.choice_id, selected_refs: nextSel }]
    : others
  choices.value = merged.length ? merged : undefined
}

function updateInvocationBind(slot: BuilderChoiceSlot, opt: BuilderInvocationOption, nextObjRef: string) {
  invocationBindDraft.value[opt.value] = nextObjRef
  const existing = slotSelections(slot)
  const existsIdx = existing.findIndex(item => (typeof item === 'string' ? item : item.ref) === opt.value)
  if (existsIdx < 0) return
  const nextSel = [...existing]
  nextSel[existsIdx] = nextObjRef ? { ref: opt.value, object_ref: nextObjRef } : opt.value
  writeSlotSelections(slot, nextSel)
}

function toggleInvocation(slot: BuilderChoiceSlot, opt: BuilderInvocationOption) {
  const existing = slotSelections(slot)
  const existsIdx = existing.findIndex(item => (typeof item === 'string' ? item : item.ref) === opt.value)
  const nextSel = [...existing]
  if (existsIdx >= 0) {
    nextSel.splice(existsIdx, 1)
  } else {
    const objRef = opt.bind_options?.length ? invBindOf(slot, opt) : ''
    const entry = objRef ? { ref: opt.value, object_ref: objRef } : opt.value
    if (nextSel.length >= slot.count) nextSel.shift()
    nextSel.push(entry)
  }
  writeSlotSelections(slot, nextSel)
}
</script>

<template>
  <section
    v-for="slot in slots"
    :key="slotKey(slot)"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2.5"
  >
    <div class="flex items-center justify-between text-xs">
      <h4 class="font-semibold text-[var(--text-primary)]">{{ slot.name || t('builderInvocationsTitle') }} *</h4>
      <span class="font-mono text-[var(--text-muted)]">{{ slotSelections(slot).length }} / {{ slot.count }}</span>
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <div
        v-for="opt in slot.options"
        :key="opt.value"
        class="rounded-xl border p-2.5 space-y-1.5"
        :class="isInvSelected(slot, opt) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/30' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
      >
        <div class="flex items-center justify-between gap-2">
          <strong class="text-xs text-[var(--text-primary)]" :title="unavailableReasonOf(opt) || undefined">{{ opt.name }}</strong>
          <DfButton size="xs" :variant="isInvSelected(slot, opt) ? 'accent-soft' : 'outline'" :data-testid="`invocation-opt-${opt.value}`" :disabled="opt.available === false && !isInvSelected(slot, opt)" @click="toggleInvocation(slot, opt)">
            {{ isInvSelected(slot, opt) ? t('selected') : t('select') }}
          </DfButton>
        </div>
        <p v-if="opt.description || opt.summary" class="text-[11px] text-[var(--text-muted)]">{{ opt.description || opt.summary }}</p>
        <select
          v-if="opt.bind_options?.length"
          :value="invBindOf(slot, opt)"
          :data-testid="`invocation-bind-${opt.value}`"
          class="h-7 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px] text-[var(--text-primary)]"
          @change="updateInvocationBind(slot, opt, ($event.target as HTMLSelectElement).value)"
        >
          <option
            v-for="b in opt.bind_options"
            :key="b.value"
            :value="b.value"
            :disabled="b.available === false && invBindOf(slot, opt) !== b.value"
          >
            {{ b.name }}
          </option>
        </select>
      </div>
    </div>
  </section>
</template>
