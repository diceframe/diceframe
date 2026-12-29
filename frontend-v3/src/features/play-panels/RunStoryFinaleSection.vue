<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, BookMarked, CheckCircle2, Download, Sparkles, XCircle } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  data: JsonRecord | null
  isGm: boolean
  busy: boolean
  finaleDraft?: { epilogue?: string; recap?: string } | null
}>(), {
  finaleDraft: null,
})

const emit = defineEmits<{
  'prepare-finale': []
  'generate-finale': [jobId: string]
  'save-materials': [payload: JsonRecord]
  'commit-finale': [payload: JsonRecord]
  'cancel-finale': [jobId: string]
  'settle-intermission': [receiptId: string]
  carry: []
  export: []
}>()

const { t } = useAppLocale()

const epilogue = ref('')
const recap = ref('')
const gmNotes = ref('')

const runId = computed(() => String(props.data?.run_id || ''))
const finale = computed<JsonRecord>(() => {
  const f = props.data?.finale
  return f && typeof f === 'object' ? (f as JsonRecord) : {}
})
const finaleJob = computed<JsonRecord | null>(() => {
  const nested = finale.value.job
  if (nested && typeof nested === 'object') return nested as JsonRecord
  if (finale.value.status === 'preparing' && finale.value.id) return finale.value
  return null
})
const finaleArchive = computed<JsonRecord | null>(() => {
  const nested = finale.value.archive
  if (nested && typeof nested === 'object') return nested as JsonRecord
  if (finale.value.status === 'ended') return finale.value
  return null
})
const finaleStatus = computed(() =>
  String(finale.value.status || (finaleArchive.value ? 'ended' : finaleJob.value ? 'preparing' : 'playing')),
)
const isEnded = computed(() => Boolean(finaleArchive.value) || finaleStatus.value === 'ended')
const isPreparing = computed(() => Boolean(finaleJob.value) && !isEnded.value)
const jobId = computed(() => String(finaleJob.value?.id || finaleJob.value?.job_id || ''))
const jobRevision = computed(() => Number(finaleJob.value?.revision ?? 0))

const blockers = computed<string[]>(() =>
  Array.isArray(props.data?.blockers) ? props.data!.blockers.map(String).filter(Boolean) : [],
)

const growth = computed<JsonRecord>(() => {
  const g = props.data?.growth
  return g && typeof g === 'object' ? (g as JsonRecord) : {}
})
const growthPending = computed<JsonRecord[]>(() =>
  Array.isArray(growth.value.pending) ? (growth.value.pending as JsonRecord[]) : [],
)
const canSettleIntermission = computed(() =>
  props.isGm && Boolean(growth.value.supported) && growthPending.value.length > 0 && !isPreparing.value && !isEnded.value,
)

const savedEpilogue = computed(() => String(finaleJob.value?.epilogue || '').trim())
const savedRecap = computed(() => String(finaleJob.value?.recap || '').trim())
const materialsDirty = computed(() =>
  epilogue.value.trim() !== savedEpilogue.value
  || recap.value.trim() !== savedRecap.value
  || gmNotes.value.trim() !== String(finaleJob.value?.gm_notes || '').trim(),
)
const canCommit = computed(() =>
  isPreparing.value && Boolean(savedEpilogue.value) && Boolean(savedRecap.value) && !materialsDirty.value,
)

watch(
  () => [jobId.value, jobRevision.value],
  () => {
    if (!finaleJob.value) return
    epilogue.value = String(finaleJob.value.epilogue || '')
    recap.value = String(finaleJob.value.recap || '')
    gmNotes.value = String(finaleJob.value.gm_notes || '')
  },
  { immediate: true },
)

watch(
  () => props.finaleDraft,
  (draft) => {
    if (!draft) return
    if (typeof draft.epilogue === 'string') epilogue.value = draft.epilogue
    if (typeof draft.recap === 'string') recap.value = draft.recap
  },
)

function saveMaterials() {
  if (!jobId.value || !epilogue.value.trim() || !recap.value.trim()) return
  emit('save-materials', {
    run_id: runId.value,
    job_id: jobId.value,
    job_revision: jobRevision.value,
    epilogue: epilogue.value.trim(),
    recap: recap.value.trim(),
    gm_notes: gmNotes.value.trim(),
  })
}

function commitFinale() {
  if (!jobId.value || !canCommit.value) return
  emit('commit-finale', {
    run_id: runId.value,
    job_id: jobId.value,
    job_revision: jobRevision.value,
    confirmed: true,
  })
}

function settleIntermission() {
  const receiptId = `intermission_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`
  emit('settle-intermission', receiptId)
}
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-3 text-xs" data-testid="run-story-finale-section">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <strong class="text-[var(--text-primary)]">{{ t('runStoryFinaleSectionTitle') }}</strong>
      <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[10.5px] text-[var(--accent-strong)]">
        {{ finaleStatus }}
      </span>
    </div>

    <!-- Intermission Growth Settlement -->
    <div
      v-if="canSettleIntermission"
      class="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)]/25 p-3 space-y-2"
      data-testid="run-story-intermission-box"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <strong class="text-[var(--accent-strong)]">
          {{ t('runStoryIntermissionTitle', { count: growthPending.length }) }}
        </strong>
        <DfButton
          size="xs"
          variant="primary"
          :loading="busy"
          :disabled="blockers.length > 0"
          data-testid="run-story-intermission-btn"
          @click="settleIntermission"
        >
          {{ t('runStoryIntermissionSettle') }}
        </DfButton>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <span
          v-for="(item, idx) in growthPending"
          :key="idx"
          class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]"
        >
          {{ item.actor_uid }} · {{ item.label || item.skill || '' }}
        </span>
      </div>
    </div>

    <!-- Playing State (Prepare Finale) -->
    <template v-if="!isPreparing && !isEnded">
      <div v-if="blockers.length" class="rounded-lg border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-2.5 space-y-1" data-testid="run-story-blockers">
        <div class="flex items-center gap-1.5 font-semibold text-[var(--warning)]">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span>{{ t('runStoryBlockersTitle') }}</span>
        </div>
        <p v-for="(item, idx) in blockers" :key="idx" class="text-[11px] text-[var(--text-primary)]">
          • {{ item }}
        </p>
      </div>

      <div v-if="isGm" class="flex flex-wrap items-center gap-2">
        <DfButton
          size="xs"
          variant="primary"
          :loading="busy"
          :disabled="blockers.length > 0"
          data-testid="run-story-prepare-btn"
          @click="emit('prepare-finale')"
        >
          <BookMarked class="h-3.5 w-3.5" />
          <span>{{ t('runStoryPrepareFinale') }}</span>
        </DfButton>
        <DfButton size="xs" variant="outline" disabled data-testid="run-story-export-btn">
          <Download class="h-3.5 w-3.5" />
          <span>{{ t('runStoryExport') }}</span>
        </DfButton>
      </div>
    </template>

    <!-- Preparing State -->
    <template v-else-if="isPreparing">
      <DfAlert variant="warning">{{ t('runStoryPreparingReadonlyHint') }}</DfAlert>

      <template v-if="isGm">
        <div class="flex flex-wrap gap-2">
          <DfButton
            size="xs"
            variant="outline"
            :loading="busy"
            data-testid="run-story-generate-finale-btn"
            @click="emit('generate-finale', jobId)"
          >
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('runStoryFinale') }}</span>
          </DfButton>
          <DfButton
            size="xs"
            variant="danger"
            :loading="busy"
            data-testid="run-story-cancel-finale-btn"
            @click="emit('cancel-finale', jobId)"
          >
            <XCircle class="h-3.5 w-3.5" />
            <span>{{ t('runStoryCancelFinale') }}</span>
          </DfButton>
        </div>

        <DfField :label="t('runStoryEpilogueLabel')" required>
          <template #default="{ id }">
            <DfTextarea
              :id="id"
              v-model="epilogue"
              rows="3"
              :disabled="busy"
              :placeholder="t('runStoryEpiloguePlaceholder')"
              data-testid="run-story-epilogue-input"
            />
          </template>
        </DfField>

        <DfField :label="t('runStoryRecapLabel')" required>
          <template #default="{ id }">
            <DfTextarea
              :id="id"
              v-model="recap"
              rows="3"
              :disabled="busy"
              :placeholder="t('runStoryRecapPlaceholder')"
              data-testid="run-story-recap-input"
            />
          </template>
        </DfField>

        <DfField :label="t('runStoryGmNotesLabel')">
          <template #default="{ id }">
            <DfTextarea
              :id="id"
              v-model="gmNotes"
              rows="2"
              :disabled="busy"
              :placeholder="t('runStoryGmNotesPlaceholder')"
              data-testid="run-story-notes-input"
            />
          </template>
        </DfField>

        <div class="flex flex-wrap items-center gap-2">
          <DfButton
            size="xs"
            variant="outline"
            :loading="busy"
            :disabled="!epilogue.trim() || !recap.trim()"
            data-testid="run-story-save-materials-btn"
            @click="saveMaterials"
          >
            {{ t('runStorySaveMaterials') }}
          </DfButton>
          <DfButton
            size="xs"
            variant="primary"
            :loading="busy"
            :disabled="!canCommit"
            data-testid="run-story-commit-finale-btn"
            @click="commitFinale"
          >
            <CheckCircle2 class="h-3.5 w-3.5" />
            <span>{{ t('runStoryCommitFinale') }}</span>
          </DfButton>
          <span v-if="!canCommit" class="text-[11px] text-[var(--text-muted)]">
            {{ t('runStorySaveBeforeCommitHint') }}
          </span>
        </div>
      </template>
    </template>

    <!-- Ended State -->
    <template v-else>
      <div v-if="finaleArchive?.epilogue" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-1">
        <div class="font-semibold text-[var(--accent-strong)]">{{ t('runStoryEpilogueLabel') }}</div>
        <p class="text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed">{{ finaleArchive.epilogue }}</p>
      </div>
      <div v-if="finaleArchive?.recap" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-1">
        <div class="font-semibold text-[var(--accent-strong)]">{{ t('runStoryRecapLabel') }}</div>
        <p class="text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed">{{ finaleArchive.recap }}</p>
      </div>
      <div class="flex flex-wrap gap-2">
        <DfButton size="xs" variant="primary" :loading="busy" data-testid="run-story-export-btn" @click="emit('export')">
          <Download class="h-3.5 w-3.5" />
          <span>{{ t('runStoryExport') }}</span>
        </DfButton>
        <DfButton v-if="isGm" size="xs" variant="outline" :loading="busy" data-testid="run-story-carry-btn" @click="emit('carry')">
          {{ t('runStoryCarry') }}
        </DfButton>
      </div>
    </template>
  </section>
</template>
