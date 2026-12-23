<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CheckCircle2, FileText, Sparkles, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useUnsavedGuard } from '@/composables'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{ open: boolean }>()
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
let stateSeq = 0

const isDirty = computed(() => props.open && (
  step.value !== 1
  || filename.value !== 'notes.md'
  || text.value.trim() !== ''
  || Boolean(previewData.value)
  || Boolean(reviewData.value)
))

function resetState() {
  stateSeq += 1
  step.value = 1
  filename.value = 'notes.md'
  text.value = ''
  busy.value = false
  previewData.value = null
  reviewData.value = null
}

const unsavedGuard = useUnsavedGuard({
  isDirty,
  active: computed(() => props.open),
  discard: resetState,
  beforeUnload: true,
  routeLeave: true,
})

watch(() => props.open, () => { resetState() })

async function handleOpenChange(next: boolean) {
  if (next) {
    emit('update:open', true)
    return
  }
  if (!(await unsavedGuard.confirmLeave({ reason: 'close' }))) return
  resetState()
  emit('update:open', false)
}

async function onFilePick(ev: Event) {
  const file = (ev.target as HTMLInputElement).files?.[0]
  if (!file) return
  const token = stateSeq
  filename.value = file.name
  const content = await file.text()
  if (token !== stateSeq) return
  text.value = content
}

async function runPreview() {
  if (!text.value.trim() || busy.value) return
  const token = stateSeq
  busy.value = true
  try {
    const nextPreview = await catalogApi.contentReview('preview', {
      text: text.value,
      filename: filename.value || 'notes.md',
      language: locale.value,
    })
    if (token !== stateSeq) return
    previewData.value = nextPreview
    step.value = 2
  } catch (err) {
    if (token !== stateSeq) return
    toast.error(errorMessage(err))
  } finally {
    if (token === stateSeq) busy.value = false
  }
}

async function runReview() {
  if (!previewData.value || busy.value) return
  const token = stateSeq
  busy.value = true
  try {
    const draft = (previewData.value.draft && typeof previewData.value.draft === 'object'
      ? previewData.value.draft
      : previewData.value) as Record<string, unknown>
    const nextReview = await catalogApi.contentReview('review', {
      ...draft,
      filename: filename.value || String(draft.filename || 'notes.md'),
      language: locale.value,
    })
    if (token !== stateSeq) return
    reviewData.value = nextReview
    step.value = 3
  } catch (err) {
    if (token !== stateSeq) return
    toast.error(errorMessage(err))
  } finally {
    if (token === stateSeq) busy.value = false
  }
}

async function runCommit() {
  if (!reviewData.value || busy.value) return
  const token = stateSeq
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
    if (token !== stateSeq) return
    toast.success(t('importSuccess'))
    emit('committed')
    resetState()
    emit('update:open', false)
  } catch (err) {
    if (token !== stateSeq) return
    toast.error(errorMessage(err))
  } finally {
    if (token === stateSeq) busy.value = false
  }
}
</script>

<template>
  <DfModal :open="open" :title="t('contentReviewTitle')" size="xl" @update:open="handleOpenChange">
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
            <DfInput v-model="filename" type="text" :aria-label="t('file')" class="h-8 w-48 rounded-lg px-2.5 font-mono text-xs" />
          </div>
          <label class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs cursor-pointer hover:border-[var(--accent-border)]">
            <Upload class="h-3.5 w-3.5" />
            <span>.md / .txt</span>
            <input type="file" accept=".md,.txt,.markdown" class="hidden" @change="onFilePick">
          </label>
        </div>
        <DfTextarea
          v-model="text"
          :rows="10"
          :aria-label="t('content')"
          :placeholder="t('contentReviewPasteHint')"
          class="p-3 text-xs leading-relaxed"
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
