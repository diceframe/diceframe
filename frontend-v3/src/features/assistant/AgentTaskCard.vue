<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertCircle } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { AgentDraftReview } from './api'
import { useAppLocale } from '@/lib/i18n'

type DraftItem = {
  id?: string
  name?: string
  text?: string
  target?: string
  references?: unknown[]
  [key: string]: unknown
}

const props = withDefaults(defineProps<{
  draftId: string
  review: AgentDraftReview
  busy?: boolean
  streaming?: boolean
}>(), {
  busy: false,
  streaming: false,
})

const emit = defineEmits<{
  edit: [draftId: string]
  review: [payload: { draft_id: string; draft: unknown }]
  save: [draftId: string]
}>()

const { t } = useAppLocale()

const items = ref<DraftItem[]>([])
const originalItemsJson = ref('[]')
const fallbackText = ref('')
const originalFallbackText = ref('')

function draftRecord(): Record<string, unknown> {
  const raw = props.review?.draft
  return raw && typeof raw === 'object' && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {}
}

const isStructured = computed(() => Array.isArray(draftRecord().items))

function syncFromProps() {
  if (isStructured.value) {
    const rawItems = draftRecord().items as unknown[]
    items.value = rawItems
      .filter((item): item is DraftItem => Boolean(item && typeof item === 'object'))
      .map(item => ({
        ...item,
        references: Array.isArray(item.references) ? [...item.references] : item.references,
      }))
    originalItemsJson.value = JSON.stringify(items.value)
  } else {
    const raw = props.review?.draft ?? props.review
    fallbackText.value = typeof raw === 'string' ? raw : JSON.stringify(raw, null, 2)
    originalFallbackText.value = fallbackText.value
  }
}

watch(() => [props.draftId, props.review], syncFromProps, { immediate: true, deep: true })

const blockers = computed(() => {
  const list = props.review?.blockers
  if (!Array.isArray(list)) return []
  return list
    .map(item => (typeof item === 'string' ? item : (item && typeof item === 'object' && 'message' in item ? String((item as Record<string, unknown>).message) : JSON.stringify(item))))
    .filter(Boolean)
})

const edited = computed(() =>
  isStructured.value
    ? JSON.stringify(items.value) !== originalItemsJson.value
    : fallbackText.value !== originalFallbackText.value,
)

const reviewed = computed(() => props.review?.ok === true && blockers.value.length === 0)
const disabled = computed(() => props.busy || props.streaming)
const reviewDisabled = computed(() => {
  if (disabled.value) return true
  if (!isStructured.value) return !fallbackText.value.trim()
  return !items.value.length || items.value.some(item =>
    !String(item.name || '').trim() || !String(item.text || '').trim() || !String(item.target || '').trim(),
  )
})
const saveDisabled = computed(() => disabled.value || edited.value || !reviewed.value)

function onEdit() {
  emit('edit', props.draftId)
}

function submitReview() {
  if (reviewDisabled.value) return
  if (isStructured.value) {
    const payload: Record<string, unknown> = {
      ...draftRecord(),
      items: items.value.map(item => ({ ...item })),
    }
    delete payload.name
    delete payload.text
    delete payload.target
    emit('review', { draft_id: props.draftId, draft: payload })
  } else {
    let parsed: unknown = fallbackText.value
    try { parsed = JSON.parse(fallbackText.value) } catch { /* keep text */ }
    emit('review', { draft_id: props.draftId, draft: parsed })
  }
}

function submitSave() {
  if (saveDisabled.value) return
  emit('save', props.draftId)
}
</script>

<template>
  <article class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/80 p-3 space-y-2.5 text-xs">
    <header class="flex items-center justify-between gap-2">
      <strong class="text-[var(--accent-strong)] font-semibold truncate">
        {{ review.kind ? `${t('agentDraftTitle')} · ${review.kind}` : t('agentDraftTitle') }}
      </strong>
      <span v-if="edited" class="px-1.5 py-0.5 rounded bg-[var(--warning-soft)] text-[var(--warning)] text-[10px] font-medium">
        {{ t('agentDraftEdited') }}
      </span>
    </header>

    <div v-if="isStructured" class="space-y-2.5">
      <div
        v-for="(item, index) in items"
        :key="String(item.id || index)"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-2"
      >
        <div class="space-y-1">
          <label class="text-[10.5px] text-[var(--text-muted)]">{{ t('name') }}</label>
          <DfInput
            :model-value="String(item.name || '')"
            :disabled="disabled"
            @update:model-value="item.name = String($event); onEdit()"
          />
        </div>
        <div class="space-y-1">
          <label class="text-[10.5px] text-[var(--text-muted)]">{{ t('description') }}</label>
          <textarea
            v-model="item.text"
            :disabled="disabled"
            rows="3"
            class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
            @input="onEdit"
          />
        </div>
        <div class="space-y-1">
          <label class="text-[10.5px] text-[var(--text-muted)]">{{ t('agentDraftTargetLabel') }}</label>
          <DfSelect
            :model-value="String(item.target || 'world')"
            size="xs"
            :disabled="disabled"
            @update:model-value="item.target = String($event); onEdit()"
          >
            <option value="world">{{ t('worldsTitle') }}</option>
            <option value="lorebook">{{ t('lorebook') }}</option>
            <option value="character_template">{{ t('charactersTitle') }}</option>
            <option value="adventure">{{ t('adventuresTitle') }}</option>
          </DfSelect>
        </div>
      </div>
    </div>

    <textarea
      v-else
      v-model="fallbackText"
      :disabled="disabled"
      rows="6"
      class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 p-2 font-mono text-[10.5px] text-[var(--text-primary)] outline-none"
      @input="onEdit"
    />

    <ul v-if="blockers.length" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2 space-y-1 text-[11px] text-[var(--danger)]">
      <li v-for="(blocker, idx) in blockers" :key="idx" class="flex items-start gap-1.5">
        <AlertCircle class="h-3.5 w-3.5 shrink-0 mt-0.5" />
        <span>{{ blocker }}</span>
      </li>
    </ul>

    <footer class="flex items-center justify-end gap-1.5 pt-1">
      <DfButton size="xs" variant="outline" :loading="busy" :disabled="reviewDisabled" @click="submitReview">
        {{ t('agentDraftReviewAction') }}
      </DfButton>
      <DfButton size="xs" variant="primary" :loading="busy" :disabled="saveDisabled" @click="submitSave">
        {{ t('saveAction') }}
      </DfButton>
    </footer>
  </article>
</template>
