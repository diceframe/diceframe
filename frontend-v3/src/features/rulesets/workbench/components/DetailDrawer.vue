<script setup lang="ts">
import { computed } from 'vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'
import { formatWorkbenchIssue } from '../errors'
import type { PlanOption, SheetEntry } from '../types.gen'

const props = withDefaults(defineProps<{
  open: boolean
  entry?: SheetEntry | null
  option?: PlanOption | null
}>(), {
  entry: null,
  option: null,
})

const emit = defineEmits<{
  'update:open': [open: boolean]
}>()

const { t } = useAppLocale()

const title = computed(() => props.entry?.label ?? props.option?.name ?? '')
const tags = computed<string[]>(() => (Array.isArray(props.entry?.tags) ? props.entry!.tags : []))
const reasons = computed(() => (Array.isArray(props.option?.unavailable_reasons) ? props.option!.unavailable_reasons : []))
</script>

<template>
  <DfModal
    :open="open"
    size="lg"
    :title="title"
    :subtitle="t('workbenchDrawer.title')"
    @update:open="(value) => emit('update:open', value)"
  >
    <div data-testid="detail-drawer" class="space-y-3 text-sm">
      <template v-if="entry">
        <p data-testid="detail-entry-value" class="text-base font-semibold text-[var(--text-primary)]">{{ entry.value }}</p>
        <p v-if="entry.detail" data-testid="detail-entry-detail" class="whitespace-pre-line text-[var(--text-secondary)]">{{ entry.detail }}</p>
        <p v-if="entry.source_ref" data-testid="detail-entry-source" class="text-xs text-[var(--text-muted)]">
          <span>{{ t('workbenchDrawer.source') }}</span>: {{ entry.source_ref }}
        </p>
        <div v-if="tags.length > 0" class="flex flex-wrap gap-1.5">
          <span
            v-for="tag in tags"
            :key="tag"
            class="rounded-md border border-[var(--border-subtle)] px-2 py-0.5 text-xs text-[var(--text-secondary)]"
          >
            {{ tag }}
          </span>
        </div>
        <p v-if="entry.automation_level" data-testid="detail-entry-automation" class="text-xs text-[var(--text-muted)]">
          {{ t(`workbenchAutomation.${entry.automation_level}`) }}
        </p>
      </template>

      <template v-else-if="option">
        <p v-if="option.description" data-testid="detail-option-description" class="whitespace-pre-line text-[var(--text-secondary)]">{{ option.description }}</p>
        <p v-if="option.source_ref" data-testid="detail-option-source" class="text-xs text-[var(--text-muted)]">
          <span>{{ t('workbenchDrawer.source') }}</span>: {{ option.source_ref }}
        </p>
        <p v-if="option.automation_level" data-testid="detail-option-automation" class="text-xs text-[var(--text-muted)]">
          {{ t(`workbenchAutomation.${option.automation_level}`) }}
        </p>
        <ul v-if="reasons.length > 0" data-testid="detail-option-reasons" class="list-disc space-y-1 pl-4 text-xs text-[var(--text-muted)]">
          <li v-for="(reason, index) in reasons" :key="index">{{ formatWorkbenchIssue(t, reason) }}</li>
        </ul>
      </template>
    </div>
  </DfModal>
</template>
