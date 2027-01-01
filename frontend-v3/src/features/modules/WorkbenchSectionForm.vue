<script setup lang="ts">
import { ref, watch } from 'vue'
import { Save } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'
import type { WorkbenchPatchOp } from './api'
import {
  buildPatchOpsFromEntries,
  sectionFieldEntries,
  type WorkbenchFieldEntry,
} from './workbenchFieldModel'

const props = defineProps<{
  draftId: string
  baseDigest: string
  sectionId: string
  plan: Record<string, unknown>
  fields: string[]
  disabled?: boolean
  saving?: boolean
}>()

const emit = defineEmits<{
  save: [ops: WorkbenchPatchOp[]]
}>()

const { t } = useAppLocale()
const entries = ref<WorkbenchFieldEntry[]>([])
const errors = ref<Record<string, string>>({})
const showNoChanges = ref(false)

function rebuild() {
  entries.value = sectionFieldEntries(props.plan, props.fields)
  errors.value = {}
  showNoChanges.value = false
}

watch(
  () => [props.draftId, props.baseDigest, props.sectionId] as const,
  rebuild,
  { immediate: true },
)

function clearNotice() {
  showNoChanges.value = false
}

function submit() {
  if (props.disabled || props.saving) return
  const result = buildPatchOpsFromEntries(entries.value)
  errors.value = result.errors
  if (Object.keys(result.errors).length) return
  if (!result.ops.length) {
    showNoChanges.value = true
    return
  }
  emit('save', result.ops)
}
</script>

<template>
  <form class="space-y-3.5" @submit.prevent="submit">
    <div v-if="!entries.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 text-xs text-[var(--text-secondary)]">
      {{ t('importWorkbenchSectionEmpty') }}
    </div>

    <DfField
      v-for="entry in entries"
      :key="entry.key"
      :label="entry.label"
      :error="errors[entry.key] ? t(errors[entry.key]) : ''"
      :hint="entry.kind === 'json' ? t('importWorkbenchJsonFieldHint') : ''"
    >
      <template #default="{ id, errorId, hintId, invalid }">
        <div v-if="entry.kind === 'boolean'" class="flex items-center gap-2.5 pt-1">
          <DfSwitch v-model="entry.checked" :label="entry.label" :disabled="disabled || saving" @update:model-value="clearNotice" />
          <span class="text-xs text-[var(--text-secondary)]">{{ entry.checked ? t('importWorkbenchBoolTrue') : t('importWorkbenchBoolFalse') }}</span>
        </div>
        <DfInput
          v-else-if="entry.kind === 'text' || entry.kind === 'number'"
          :id="id"
          v-model="entry.text"
          :type="entry.kind === 'number' ? 'number' : 'text'"
          :disabled="disabled || saving"
          :aria-describedby="invalid ? errorId : hintId"
          :aria-invalid="invalid || undefined"
          @update:model-value="clearNotice"
        />
        <DfTextarea
          v-else
          :id="id"
          v-model="entry.text"
          :rows="4"
          class="font-mono text-xs"
          :disabled="disabled || saving"
          :aria-describedby="invalid ? errorId : hintId"
          :aria-invalid="invalid || undefined"
          @update:model-value="clearNotice"
        />
      </template>
    </DfField>

    <div class="flex flex-wrap items-center gap-3 pt-1">
      <DfButton size="sm" variant="primary" :loading="saving" :disabled="disabled || saving" @click="submit">
        <Save class="h-3.5 w-3.5" />
        <span>{{ t('importWorkbenchSaveSection') }}</span>
      </DfButton>
      <span v-if="showNoChanges" class="text-xs text-[var(--text-muted)]">{{ t('importWorkbenchNoChanges') }}</span>
      <span v-else-if="disabled" class="text-xs text-[var(--text-muted)]">{{ t('importWorkbenchEditingLocked') }}</span>
    </div>
  </form>
</template>
