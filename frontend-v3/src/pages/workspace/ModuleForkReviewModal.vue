<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, CheckCircle2, Copy } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { modulesFeatureApi, type ForkDraft, type ForkReview } from '@/features/modules/api'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { stableRowKey } from '@/lib/stableKey'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  moduleId: string
  selector: unknown | null
}>()

const emit = defineEmits<{
  close: []
  saved: []
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const draft = ref<ForkDraft | null>(null)
const review = ref<ForkReview | null>(null)
const payloadJson = ref('')
const checkedSnapshot = ref('')
const userReviewed = ref(false)
const busy = ref<'idle' | 'review' | 'commit'>('idle')
const errorText = ref('')
const jsonError = ref('')

const currentSnapshot = computed(() => JSON.stringify({ copy_id: draft.value?.copy_id || '', payloadJson: payloadJson.value }))
const isDirty = computed(() => Boolean(checkedSnapshot.value) && checkedSnapshot.value !== currentSnapshot.value)
const blockers = computed(() => review.value?.blockers || [])
const commitPlanItems = computed(() => {
  const plan = review.value?.commit_plan
  if (!plan || typeof plan !== 'object') return []
  const items = (plan as Record<string, unknown>).items
  return Array.isArray(items) ? (items as Array<Record<string, unknown>>) : []
})
const commitPlanSummary = computed(() => {
  const plan = review.value?.commit_plan
  if (!plan || typeof plan !== 'object') return ''
  const rec = plan as Record<string, unknown>
  return String(rec.summary || rec.description || '')
})
const canCommit = computed(() =>
  Boolean(draft.value)
  && Boolean(review.value)
  && !isDirty.value
  && !jsonError.value
  && blockers.value.length === 0
  && userReviewed.value
  && busy.value === 'idle',
)

function parseDraftPayload(): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(payloadJson.value) as unknown
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      jsonError.value = t('modForkInvalidJson')
      return null
    }
    jsonError.value = ''
    return parsed as Record<string, unknown>
  } catch {
    jsonError.value = t('modForkInvalidJson')
    return null
  }
}

async function runReview(initial = false) {
  if (!props.moduleId || !props.selector || busy.value !== 'idle') return
  busy.value = 'review'
  userReviewed.value = false
  errorText.value = ''
  try {
    let res: ForkReview
    if (initial || !draft.value) {
      res = await modulesFeatureApi.forkPreview(props.moduleId, props.selector, locale.value)
    } else {
      const parsed = parseDraftPayload()
      if (!parsed) { busy.value = 'idle'; return }
      const nextDraft: ForkDraft = { ...draft.value, payload: parsed }
      res = await modulesFeatureApi.forkReview(props.moduleId, nextDraft)
    }
    if (!res.ok) throw new Error(res.error || t('requestFailed'))
    draft.value = res.draft
    review.value = res
    payloadJson.value = JSON.stringify(res.draft?.payload || {}, null, 2)
    jsonError.value = ''
    checkedSnapshot.value = JSON.stringify({ copy_id: res.draft?.copy_id || '', payloadJson: payloadJson.value })
  } catch (err) {
    checkedSnapshot.value = ''
    errorText.value = errorMessage(err)
  } finally {
    busy.value = 'idle'
  }
}

async function commitFork() {
  if (!canCommit.value || !draft.value || !review.value) return
  const parsed = parseDraftPayload()
  if (!parsed) return
  busy.value = 'commit'
  errorText.value = ''
  try {
    const res = await modulesFeatureApi.forkCommit(props.moduleId, {
      ...draft.value,
      payload: parsed,
      reviewed: userReviewed.value,
      plan_digest: review.value.plan_digest,
    })
    if (res.ok === false) throw new Error(String(res.error || t('requestFailed')))
    toast.success(t('settingsSaved'))
    emit('saved')
    emit('close')
  } catch (err) {
    errorText.value = errorMessage(err)
  } finally {
    busy.value = 'idle'
  }
}

watch(() => [props.open, props.moduleId, props.selector] as const, ([isOpen]) => {
  if (isOpen) {
    draft.value = null
    review.value = null
    payloadJson.value = ''
    checkedSnapshot.value = ''
    userReviewed.value = false
    errorText.value = ''
    jsonError.value = ''
    void runReview(true)
  }
}, { immediate: true })
</script>

<template>
  <DfModal :open="open" :title="t('modForkReviewTitle')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-3 text-xs">
      <p class="text-[var(--text-muted)]">{{ t('modForkReviewHint') }}</p>

      <div v-if="errorText" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-[var(--danger)] flex items-center gap-2">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>{{ errorText }}</span>
      </div>

      <template v-if="draft && review">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2">
            <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('agentDraftTargetLabel') }}</span>
            <strong class="text-[var(--text-primary)] font-mono">{{ review.target || '—' }}</strong>
          </div>
          <div class="space-y-1">
            <label class="text-[10.5px] text-[var(--text-muted)]">{{ t('modForkCopyId') }}</label>
            <DfInput v-model="draft.copy_id" :disabled="busy !== 'idle'" />
          </div>
        </div>

        <!-- Editable Draft Payload -->
        <div class="space-y-1">
          <label class="text-[11.5px] font-medium text-[var(--text-secondary)]">{{ t('modForkDraftPayload') }}</label>
          <textarea
            v-model="payloadJson"
            rows="9"
            :disabled="busy !== 'idle'"
            class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/75 p-3 font-mono text-[11px] text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
          />
          <p v-if="jsonError" class="text-[11px] text-[var(--danger)]">{{ jsonError }}</p>
          <p v-else-if="isDirty" class="text-[11px] text-[var(--warning)]">{{ t('modForkDirtyHint') }}</p>
        </div>

        <!-- Commit Plan Overview -->
        <section v-if="commitPlanSummary || commitPlanItems.length" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1.5">
          <strong class="inline-flex items-center gap-1.5 text-[var(--accent-strong)]">
            <CheckCircle2 class="h-3.5 w-3.5" />
            <span>{{ t('modForkCommitPlan') }}</span>
          </strong>
          <p v-if="commitPlanSummary" class="text-[var(--text-secondary)]">{{ commitPlanSummary }}</p>
          <ul v-if="commitPlanItems.length" class="space-y-1">
            <li
              v-for="(item, i) in commitPlanItems"
              :key="stableRowKey(item, 'plan')"
              class="rounded bg-[var(--bg-surface-1)] px-2.5 py-1.5 flex items-center justify-between gap-2"
            >
              <span class="font-medium text-[var(--text-primary)] truncate">{{ item.title || item.name || item.target || item.id || `#${i + 1}` }}</span>
              <span class="font-mono text-[10.5px] text-[var(--text-muted)]">{{ item.action || item.kind || '' }}</span>
            </li>
          </ul>
        </section>

        <!-- Blockers -->
        <div v-if="blockers.length" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-3 space-y-1 text-[var(--danger)]">
          <strong>{{ t('modBlockersTitle') }}</strong>
          <ul class="list-disc pl-4 space-y-0.5">
            <li v-for="(b, i) in blockers" :key="`${i}-${b}`">{{ b }}</li>
          </ul>
        </div>

        <!-- Explicit User Review Confirmation -->
        <label class="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2 cursor-pointer">
          <input
            v-model="userReviewed"
            type="checkbox"
            :disabled="busy !== 'idle' || isDirty || blockers.length > 0"
            class="accent-[var(--accent)]"
          />
          <span class="text-[var(--text-primary)]">{{ t('modForkReviewedConfirm') }}</span>
        </label>
      </template>
    </div>

    <template #footer>
      <DfButton size="sm" variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton size="sm" variant="outline" :loading="busy === 'review'" :disabled="busy !== 'idle'" @click="runReview(false)">
        {{ t('modForkValidate') }}
      </DfButton>
      <DfButton size="sm" variant="primary" :loading="busy === 'commit'" :disabled="!canCommit" @click="commitFork">
        <Copy class="h-3.5 w-3.5" />
        <span>{{ t('modForkAction') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
