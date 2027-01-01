<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FilePlus2, FileUp, RefreshCw } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfField from '@/components/ui/DfField.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfSelect, { type DfSelectOption } from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import type { WorkbenchDraft, WorkbenchProfileDescriptor } from './api'
import { statusBadgeVariant, statusLabelKey } from './workbenchFieldModel'

const props = defineProps<{
  profiles: WorkbenchProfileDescriptor[]
  drafts: WorkbenchDraft[]
  activeDraftId: string
  creating: boolean
}>()

const emit = defineEmits<{
  createTemplate: [input: { runtime: string; profile?: string; version?: number }]
  createFile: [file: File]
  select: [draftId: string]
  refresh: []
}>()

const { t } = useAppLocale()
const selectedProfileKey = ref('')
const selectedVersion = ref<string | number>('')
const planFile = ref<File | null>(null)

const profileOptions = computed<DfSelectOption[]>(() =>
  props.profiles.map(item => ({
    value: `${item.runtime}::${item.profile}`,
    label: `${item.label} (${item.runtime}:${item.profile})`,
  })),
)

const selectedDescriptor = computed(() => {
  const [runtime, profile] = selectedProfileKey.value.split('::')
  return props.profiles.find(item => item.runtime === runtime && item.profile === profile) || null
})

const versionOptions = computed<DfSelectOption[]>(() =>
  (selectedDescriptor.value?.plan_versions || []).map(version => ({ value: version, label: String(version) })),
)

watch(profileOptions, (options) => {
  if (!options.some(option => option.value === selectedProfileKey.value)) {
    selectedProfileKey.value = options.length ? String(options[0].value) : ''
  }
}, { immediate: true })

watch(selectedDescriptor, (descriptor) => {
  const versions = descriptor?.plan_versions || []
  if (!versions.some(version => version === Number(selectedVersion.value))) {
    selectedVersion.value = versions[0] ?? ''
  }
}, { immediate: true })

const canCreateTemplate = computed(() => Boolean(selectedDescriptor.value) && !props.creating)

function submitTemplate() {
  const descriptor = selectedDescriptor.value
  if (!descriptor || props.creating) return
  const version = Number(selectedVersion.value)
  emit('createTemplate', {
    runtime: descriptor.runtime,
    profile: descriptor.profile,
    ...(Number.isFinite(version) && version > 0 ? { version } : {}),
  })
}

function submitFile() {
  if (planFile.value && !props.creating) emit('createFile', planFile.value)
}

function draftCardTitle(draft: WorkbenchDraft): string {
  return draft.package?.plugin_id || draft.draft_id.slice(0, 8)
}
</script>

<template>
  <div class="space-y-4">
    <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3 text-xs">
      <div class="flex items-center justify-between gap-2">
        <h2 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchNewDraftTitle') }}</h2>
        <DfButton size="xs" variant="ghost" :aria-label="t('importWorkbenchRefreshDrafts')" @click="emit('refresh')">
          <RefreshCw class="h-3.5 w-3.5" />
        </DfButton>
      </div>
      <p class="text-[var(--text-secondary)]">{{ t('importWorkbenchNewDraftDesc') }}</p>

      <DfField :label="t('importWorkbenchProfileLabel')">
        <template #default="{ id }">
          <DfSelect :id="id" v-model="selectedProfileKey" size="md" :options="profileOptions" :aria-label="t('importWorkbenchProfileLabel')" />
        </template>
      </DfField>

      <DfField v-if="versionOptions.length > 1" :label="t('importWorkbenchVersionLabel')">
        <template #default="{ id }">
          <DfSelect :id="id" v-model="selectedVersion" size="md" :options="versionOptions" :aria-label="t('importWorkbenchVersionLabel')" />
        </template>
      </DfField>

      <DfButton size="sm" variant="primary" class="w-full" :loading="creating" :disabled="!canCreateTemplate" @click="submitTemplate">
        <FilePlus2 class="h-3.5 w-3.5" />
        <span>{{ t('importWorkbenchCreateFromTemplate') }}</span>
      </DfButton>

      <div class="pt-2 border-t border-[var(--border-subtle)] space-y-2.5">
        <p class="font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchUploadTitle') }}</p>
        <DfFilePicker :file="planFile" accept=".json,application/json" :disabled="creating" @update:file="planFile = $event" />
        <DfButton size="sm" variant="outline" class="w-full" :disabled="!planFile || creating" @click="submitFile">
          <FileUp class="h-3.5 w-3.5" />
          <span>{{ t('importWorkbenchCreateFromUpload') }}</span>
        </DfButton>
      </div>
    </section>

    <section class="space-y-2.5">
      <h2 class="px-1 text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchSavedDraftsTitle', { count: drafts.length }) }}</h2>
      <DfEmptyState
        v-if="!drafts.length"
        :title="t('importWorkbenchEmptyDraftsTitle')"
        :description="t('importWorkbenchEmptyDraftsDesc')"
      />
      <div
        v-for="draft in drafts"
        :key="draft.draft_id"
        class="rounded-xl border p-3 space-y-2 transition-colors"
        :class="draft.draft_id === activeDraftId
          ? 'border-[var(--accent-border)] bg-[var(--bg-active)]/40'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
      >
        <div class="flex flex-wrap items-center justify-between gap-1.5">
          <span class="font-mono text-xs font-semibold text-[var(--text-primary)] truncate">{{ draftCardTitle(draft) }}</span>
          <DfBadge :variant="statusBadgeVariant(draft.status)">{{ t(statusLabelKey(draft.status)) }}</DfBadge>
        </div>
        <p class="text-[11.5px] text-[var(--text-muted)]">{{ draft.runtime }} · {{ draft.profile }} · v{{ draft.plan_version }}</p>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <DfBadge v-if="draft.interrupted" variant="warning">{{ t('importWorkbenchInterruptedBadge') }}</DfBadge>
          <DfButton
            size="xs"
            :variant="draft.draft_id === activeDraftId ? 'primary' : 'outline'"
            class="ml-auto"
            @click="emit('select', draft.draft_id)"
          >
            {{ t('importWorkbenchOpenDraft') }}
          </DfButton>
        </div>
      </div>
    </section>
  </div>
</template>
