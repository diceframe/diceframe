<script setup lang="ts">
import { computed, ref } from 'vue'
import { Image as ImageIcon, Sparkles, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  speakersData: JsonRecord | null
  storyboardData: JsonRecord | null
  isGm: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  'merge-speakers': [sourceId: string, targetId: string]
  'analyze-storyboard': []
  'generate-round-image': []
  'open-storyboard-modal': []
}>()

const { t } = useAppLocale()
const mergeSourceId = ref('')
const mergeTargetId = ref('')

const speakersList = computed<JsonRecord[]>(() => {
  const raw = props.speakersData?.speakers || props.speakersData?.items
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

const speakerOptions = computed(() =>
  speakersList.value.map(s => ({
    value: String(s.id || s.speaker_id || s.name || ''),
    label: String(s.name || s.id || ''),
  })),
)

const storyboardPanels = computed<JsonRecord[]>(() => {
  const raw = props.storyboardData?.panels || (props.storyboardData?.candidate as JsonRecord | undefined)?.panels
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

function doMerge() {
  if (!mergeSourceId.value || !mergeTargetId.value || mergeSourceId.value === mergeTargetId.value) return
  emit('merge-speakers', mergeSourceId.value, mergeTargetId.value)
}
</script>

<template>
  <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
    <!-- Story Speakers -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
      <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
        <Users class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ t('speakersMergeTitle') }}</span>
      </div>
      <div v-if="isGm && speakerOptions.length >= 2" class="space-y-2">
        <DfField :label="t('speakersMergeSourceLabel')">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              v-model="mergeSourceId"
              :options="speakerOptions"
              :aria-label="t('speakersMergeSourceLabel')"
              data-testid="speakers-merge-source"
            />
          </template>
        </DfField>
        <DfField :label="t('speakersMergeTargetLabel')">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              v-model="mergeTargetId"
              :options="speakerOptions"
              :aria-label="t('speakersMergeTargetLabel')"
              data-testid="speakers-merge-target"
            />
          </template>
        </DfField>
        <DfButton size="xs" variant="primary" :loading="busy" :disabled="!mergeSourceId || !mergeTargetId || mergeSourceId === mergeTargetId" @click="doMerge">
          {{ t('speakersMergeTitle') }}
        </DfButton>
      </div>
      <div class="space-y-1.5 max-h-52 overflow-y-auto">
        <p v-if="!speakersList.length" class="text-xs text-[var(--text-muted)]">{{ t('storyPortraitsEmpty') }}</p>
        <div
          v-for="(sp, idx) in speakersList"
          :key="idx"
          class="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-xs flex items-center justify-between gap-2"
        >
          <span class="truncate text-[var(--text-primary)]">{{ sp.name || sp.id }}</span>
          <span class="font-mono text-[10.5px] text-[var(--text-muted)] shrink-0">{{ sp.lines_count ?? '' }}</span>
        </div>
      </div>
    </div>

    <!-- Storyboard Structured Cards -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
          <ImageIcon class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('storyboardGallery') }}</span>
        </div>
        <DfButton v-if="isGm" size="xs" variant="ghost" @click="emit('open-storyboard-modal')">
          {{ t('open') }}
        </DfButton>
      </div>
      <div v-if="isGm" class="flex flex-wrap gap-2">
        <DfButton size="xs" variant="outline" :loading="busy" @click="emit('analyze-storyboard')">
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('storyboardAnalyze') }}</span>
        </DfButton>
        <DfButton size="xs" variant="primary" :loading="busy" @click="emit('generate-round-image')">
          <ImageIcon class="h-3.5 w-3.5" />
          <span>{{ t('storyboardGenerateRound') }}</span>
        </DfButton>
      </div>
      <div v-if="storyboardPanels.length" class="space-y-2 max-h-52 overflow-y-auto">
        <article
          v-for="(panel, idx) in storyboardPanels"
          :key="idx"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1 text-xs"
        >
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--accent-strong)]">{{ t('storyboardPanelLabel', { index: idx + 1 }) }} · {{ panel.location || '' }}</strong>
          </div>
          <p v-if="Array.isArray(panel.participants) && panel.participants.length" class="text-[11px] text-[var(--text-muted)]">
            {{ (panel.participants as string[]).join(', ') }}
          </p>
          <p class="text-[var(--text-secondary)] leading-relaxed">{{ panel.description || '' }}</p>
        </article>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)]">{{ t('storyboardNotAnalyzed') }}</p>
    </div>
  </div>
</template>
