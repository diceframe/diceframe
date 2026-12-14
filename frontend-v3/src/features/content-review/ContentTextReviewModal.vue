<script setup lang="ts">
import { ref } from 'vue'
import { CheckCircle2, FileText, Sparkles, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

defineProps<{ open: boolean }>()
const emit = defineEmits<{
  'update:open': [value: boolean]
  committed: []
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const step = ref<1 | 2 | 3>(1)
const filename = ref('notes.md')
const text = ref('')
const busy = ref(false)
const previewData = ref<Record<string, unknown> | null>(null)
const reviewData = ref<Record<string, unknown> | null>(null)
const conflictPolicy = ref<'fork' | 'overwrite' | 'skip'>('fork')

async function onFilePick(ev: Event) {
  const file = (ev.target as HTMLInputElement).files?.[0]
  if (!file) return
  filename.value = file.name
  text.value = await file.text()
}

async function runPreview() {
  if (!text.value.trim() || busy.value) return
  busy.value = true
  try {
    previewData.value = await catalogApi.contentReview('preview', {
      text: text.value,
      filename: filename.value || 'notes.md',
      language: locale.value,
    })
    step.value = 2
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function runReview() {
  if (!previewData.value || busy.value) return
  busy.value = true
  try {
    const draft = (previewData.value.draft && typeof previewData.value.draft === 'object'
      ? previewData.value.draft
      : previewData.value) as Record<string, unknown>
    reviewData.value = await catalogApi.contentReview('review', {
      ...draft,
      filename: filename.value || String(draft.filename || 'notes.md'),
      language: locale.value,
    })
    step.value = 3
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function runCommit() {
  if (!reviewData.value || busy.value) return
  busy.value = true
  try {
    const draft = (reviewData.value.draft && typeof reviewData.value.draft === 'object'
      ? reviewData.value.draft
      : reviewData.value) as Record<string, unknown>
    await catalogApi.contentReview('commit', {
      ...draft,
      reviewed: true,
      plan_digest: reviewData.value.plan_digest,
    })
    toast.success(t('importSuccess'))
    emit('committed')
    emit('update:open', false)
    step.value = 1
    previewData.value = null
    reviewData.value = null
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <DfModal :open="open" :title="t('contentReviewTitle')" size="xl" @update:open="emit('update:open', $event)">
    <div class="space-y-4">
      <p class="text-xs text-[var(--text-muted)]">{{ t('contentReviewSubtitle') }}</p>

      <!-- 3-Stage Stepper -->
      <div class="grid grid-cols-3 gap-2 text-xs">
        <div
          v-for="(label, idx) in [t('contentReviewStepPreview'), t('contentReviewStepReview'), t('contentReviewStepCommit')]"
          :key="label"
          class="rounded-xl border px-3 py-2 font-semibold text-center"
          :class="step === idx + 1 ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
        >
          {{ label }}
        </div>
      </div>

      <!-- Stage 1 -->
      <div v-if="step === 1" class="space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <FileText class="h-4 w-4 text-[var(--accent-strong)]" />
            <input v-model="filename" type="text" class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-xs font-mono">
          </div>
          <label class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs cursor-pointer hover:border-[var(--accent-border)]">
            <Upload class="h-3.5 w-3.5" />
            <span>.md / .txt</span>
            <input type="file" accept=".md,.txt,.markdown" class="hidden" @change="onFilePick">
          </label>
        </div>
        <textarea
          v-model="text"
          rows="10"
          :placeholder="t('contentReviewPasteHint')"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] leading-relaxed"
        />
        <div class="flex justify-end">
          <DfButton size="sm" variant="primary" :disabled="!text.trim()" :loading="busy" @click="runPreview">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('contentReviewStepPreview') }}</span>
          </DfButton>
        </div>
      </div>

      <!-- Stage 2 -->
      <div v-else-if="step === 2" class="space-y-3">
        <pre class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-72">{{ JSON.stringify(previewData, null, 2) }}</pre>
        <div class="flex items-center justify-between gap-2">
          <DfButton size="sm" variant="ghost" @click="step = 1">{{ t('cancel') }}</DfButton>
          <DfButton size="sm" variant="primary" :loading="busy" @click="runReview">
            <span>{{ t('contentReviewStepReview') }}</span>
          </DfButton>
        </div>
      </div>

      <!-- Stage 3 -->
      <div v-else class="space-y-3">
        <pre class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)] p-3 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-72">{{ JSON.stringify(reviewData, null, 2) }}</pre>
        <div class="flex items-center justify-between gap-2">
          <DfButton size="sm" variant="ghost" @click="step = 2">{{ t('cancel') }}</DfButton>
          <DfButton size="sm" variant="primary" :loading="busy" @click="runCommit">
            <CheckCircle2 class="h-3.5 w-3.5" />
            <span>{{ t('contentReviewStepCommit') }}</span>
          </DfButton>
        </div>
      </div>
    </div>
  </DfModal>
</template>
