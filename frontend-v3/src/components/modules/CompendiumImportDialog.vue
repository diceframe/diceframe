<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { AlertTriangle, CheckCircle2, FileUp, RotateCcw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { ApiError, errorMessage } from '@/api/client'
import {
  CLIENT_REF_PATTERN,
  CONTENT_IMPORT_MAX_BYTES,
  commitContentImport,
  compendiumClientRef,
  compendiumSyncItem,
  contentInstallId,
  previewContentImport,
  type ContentSyncCommitResponse,
  type ContentSyncDecision,
  type ContentSyncPreviewResponse,
  type ContentSyncWarning,
} from '@/api/modules/contentSync'
import { useAppLocale } from '@/lib/i18n'

defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: []; 'update:open': [value: boolean]; imported: [] }>()

const { t } = useAppLocale()

const documentText = ref('')
const fileName = ref('')
const packRef = ref('')
const preview = ref<ContentSyncPreviewResponse | null>(null)
const result = ref<ContentSyncCommitResponse | null>(null)
const decisions = reactive<Record<string, ContentSyncDecision | ''>>({})
const busy = ref<'idle' | 'preview' | 'commit'>('idle')
const errorText = ref('')
const stale = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)

const warnings = computed<ContentSyncWarning[]>(
  () => preview.value?.items.flatMap(item => item.warnings || []) || [],
)
const matchedItems = computed(() => preview.value?.items.filter(item => item.existing) || [])
const allDecided = computed(() => matchedItems.value.every(item => Boolean(decisions[item.client_ref])))
const packRefValid = computed(() => CLIENT_REF_PATTERN.test(packRef.value))
const canPreview = computed(() => Boolean(documentText.value) && packRefValid.value && busy.value === 'idle')
const canCommit = computed(() => Boolean(preview.value) && allDecided.value && busy.value === 'idle' && !result.value)

function decisionLabel(decision: ContentSyncDecision): string {
  if (decision === 'update') return t('compendiumDecisionUpdate')
  if (decision === 'duplicate') return t('compendiumDecisionDuplicate')
  return t('compendiumDecisionSkip')
}

function actionLabel(action: string): string {
  const map: Record<string, string> = {
    create: 'compendiumActionCreate',
    update: 'compendiumActionUpdate',
    unchanged: 'compendiumActionUnchanged',
    unsupported: 'compendiumActionUnsupported',
  }
  return map[action] ? t(map[action]) : action
}

function statusLabel(status: string): string {
  const map: Record<string, string> = {
    created: 'compendiumStatusCreated',
    updated: 'compendiumStatusUpdated',
    duplicated: 'compendiumStatusDuplicated',
    skipped: 'compendiumStatusSkipped',
    unchanged: 'compendiumStatusUnchanged',
    error: 'compendiumStatusError',
    not_attempted: 'compendiumStatusNotAttempted',
  }
  return map[status] ? t(map[status]) : status
}

async function selectFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || busy.value !== 'idle') return
  errorText.value = ''
  stale.value = false
  preview.value = null
  result.value = null
  documentText.value = ''
  fileName.value = file.name
  packRef.value = compendiumClientRef(file.name)
  for (const key of Object.keys(decisions)) delete decisions[key]
  if (file.size > CONTENT_IMPORT_MAX_BYTES) {
    errorText.value = t('compendiumFileTooLarge')
    return
  }
  documentText.value = await file.text()
}

async function runPreview() {
  if (!canPreview.value) return
  busy.value = 'preview'
  errorText.value = ''
  stale.value = false
  try {
    const response = await previewContentImport(
      { kind: 'device', id: contentInstallId() },
      [compendiumSyncItem(packRef.value, documentText.value)],
    )
    preview.value = response
    result.value = null
    for (const key of Object.keys(decisions)) delete decisions[key]
  } catch (err) {
    preview.value = null
    errorText.value = errorMessage(err)
  } finally {
    busy.value = 'idle'
  }
}

async function commit() {
  if (!canCommit.value || !preview.value) return
  busy.value = 'commit'
  errorText.value = ''
  try {
    const chosen: Record<string, ContentSyncDecision> = {}
    for (const item of preview.value.items) {
      const decision = decisions[item.client_ref]
      if (decision) chosen[item.client_ref] = decision
    }
    const response = await commitContentImport(
      { kind: 'device', id: contentInstallId() },
      [compendiumSyncItem(packRef.value, documentText.value)],
      preview.value.plan_digest,
      chosen,
    )
    result.value = response
    stale.value = false
    emit('imported')
  } catch (err) {
    if (err instanceof ApiError && err.code === 'PLAN_STALE') {
      stale.value = true
    } else {
      errorText.value = errorMessage(err)
    }
  } finally {
    busy.value = 'idle'
  }
}

function startOver() {
  if (busy.value !== 'idle') return
  documentText.value = ''
  fileName.value = ''
  packRef.value = ''
  preview.value = null
  result.value = null
  errorText.value = ''
  stale.value = false
  for (const key of Object.keys(decisions)) delete decisions[key]
  if (fileInput.value) fileInput.value.value = ''
}

function close() {
  startOver()
  emit('update:open', false)
  emit('close')
}
</script>

<template>
  <DfModal :open="open" :title="t('modCompendiumImport')" width="max-w-2xl" @close="close">
    <div class="space-y-3 text-xs">
      <p class="text-[var(--text-secondary)]">{{ t('modCompendiumHint') }}</p>

      <template v-if="!result">
        <div class="space-y-2.5">
          <div class="flex flex-wrap items-center gap-2">
            <label class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] cursor-pointer hover:border-[var(--accent-border)]">
              <FileUp class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
              <span>{{ t('compendiumChooseFile') }}</span>
              <input
                ref="fileInput"
                type="file"
                accept=".json,.jsonl,.ndjson,.yaml,.yml"
                class="hidden"
                :disabled="busy !== 'idle'"
                @change="selectFile"
              />
            </label>
            <span v-if="fileName" class="font-mono text-[11px] text-[var(--text-muted)] truncate">{{ fileName }}</span>
          </div>

          <div class="space-y-1">
            <label class="text-[11.5px] font-medium text-[var(--text-secondary)]">{{ t('compendiumPackRef') }}</label>
            <DfInput
              v-model="packRef"
              :disabled="busy !== 'idle' || Boolean(preview)"
              :placeholder="t('compendiumPackRefPlaceholder')"
            />
            <p v-if="packRef && !packRefValid" class="text-[11px] text-[var(--danger)]">{{ t('compendiumPackRefInvalid') }}</p>
          </div>
        </div>
      </template>

      <div v-if="errorText" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-[var(--danger)] flex items-center gap-2">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>{{ errorText }}</span>
      </div>

      <div v-if="stale" class="rounded-lg border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 flex flex-wrap items-center justify-between gap-2 text-[var(--warning)]">
        <span>{{ t('compendiumStaleHint') }}</span>
        <DfButton size="xs" variant="outline" :disabled="busy !== 'idle'" @click="runPreview">
          {{ t('compendiumRePreview') }}
        </DfButton>
      </div>

      <!-- Preview Plan & Conflict Resolution -->
      <section v-if="preview && !result" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-3">
        <div class="flex items-center justify-between gap-2">
          <strong class="text-[var(--accent-strong)]">{{ t('compendiumPlanTitle') }} ({{ preview.items.length }})</strong>
        </div>

        <div class="space-y-2 max-h-72 overflow-y-auto pr-1">
          <article
            v-for="item in preview.items"
            :key="item.client_ref"
            class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <strong class="text-[var(--text-primary)] truncate">{{ item.existing?.name || item.client_ref }}</strong>
              <span
                class="px-2 py-0.5 rounded-full text-[10.5px] font-semibold"
                :class="item.action === 'unsupported'
                  ? 'bg-[var(--danger-soft)] text-[var(--danger)]'
                  : item.action === 'create'
                    ? 'bg-[var(--success-soft)] text-[var(--success)]'
                    : 'bg-[var(--accent-soft)] text-[var(--accent-strong)]'"
              >
                {{ actionLabel(item.action) }}
              </span>
            </div>
            <div class="text-[11px] font-mono text-[var(--text-muted)]">{{ item.client_ref }}</div>

            <template v-if="item.existing">
              <div class="flex flex-wrap gap-2 text-[11px] text-[var(--text-secondary)]">
                <span>+{{ item.existing.entries_add ?? 0 }} / ~{{ item.existing.entries_update ?? 0 }} / -{{ item.existing.entries_remove ?? 0 }}</span>
                <span v-if="item.existing.server_modified === true" class="text-[var(--warning)] font-medium">
                  {{ t('compendiumServerModified') }}
                </span>
              </div>
              <div class="space-y-1">
                <label class="text-[11px] text-[var(--text-secondary)]">{{ t('compendiumDecisionLabel') }}</label>
                <DfSelect
                  :model-value="decisions[item.client_ref] || ''"
                  size="xs"
                  :disabled="busy !== 'idle'"
                  @update:model-value="decisions[item.client_ref] = String($event) as ContentSyncDecision | ''"
                >
                  <option value="" disabled>{{ t('compendiumDecisionPlaceholder') }}</option>
                  <option v-for="dec in item.allowed" :key="dec" :value="dec">{{ decisionLabel(dec) }}</option>
                </DfSelect>
              </div>
            </template>

            <p v-if="item.action === 'unsupported' && item.reason" class="text-[11px] text-[var(--danger)]">{{ item.reason }}</p>
          </article>
        </div>

        <p v-if="!allDecided" class="text-[11px] text-[var(--warning)]">{{ t('compendiumDecisionRequired') }}</p>

        <div v-if="warnings.length" class="rounded-lg border border-[var(--warning)]/35 bg-[var(--warning-soft)]/60 p-2.5 space-y-1">
          <strong class="block text-[11px] text-[var(--warning)]">{{ t('modWarningsTitle') }} ({{ warnings.length }})</strong>
          <ul class="list-disc pl-4 space-y-0.5 text-[11px] text-[var(--text-secondary)]">
            <li v-for="(w, i) in warnings" :key="i">
              <span class="font-mono text-[10px] mr-1">[{{ w.code }}]</span>{{ w.message }}
            </li>
          </ul>
        </div>
      </section>

      <!-- Commit Receipt -->
      <section v-if="result" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-2.5">
        <div class="flex items-center gap-2 font-semibold" :class="result.ok ? 'text-[var(--success)]' : 'text-[var(--warning)]'">
          <CheckCircle2 v-if="result.ok" class="h-4 w-4" />
          <AlertTriangle v-else class="h-4 w-4" />
          <span>{{ result.ok ? t('importSuccess') : t('compendiumReceiptPartial') }}</span>
        </div>
        <ul class="space-y-1.5 max-h-60 overflow-y-auto">
          <li
            v-for="row in result.items"
            :key="row.client_ref"
            class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--bg-surface-1)] px-2.5 py-1.5"
          >
            <code class="font-mono text-[11px] text-[var(--text-primary)]">{{ row.canonical_id || row.client_ref }}</code>
            <span
              class="px-2 py-0.5 rounded-full text-[10.5px] font-semibold"
              :class="row.status === 'error' ? 'bg-[var(--danger-soft)] text-[var(--danger)]' : 'bg-[var(--accent-soft)] text-[var(--accent-strong)]'"
            >
              {{ statusLabel(row.status) }}
            </span>
            <span v-if="row.error" class="w-full text-[11px] text-[var(--danger)]">{{ row.error }}</span>
          </li>
        </ul>
      </section>
    </div>

    <template #footer>
      <DfButton v-if="result" size="sm" variant="outline" @click="startOver">
        <RotateCcw class="h-3.5 w-3.5" />
        <span>{{ t('compendiumStartOver') }}</span>
      </DfButton>
      <DfButton size="sm" variant="ghost" @click="close">{{ t('close') }}</DfButton>
      <DfButton
        v-if="!preview && !result"
        size="sm"
        variant="primary"
        :loading="busy === 'preview'"
        :disabled="!canPreview"
        @click="runPreview"
      >
        {{ t('loreImportPreview') }}
      </DfButton>
      <DfButton
        v-if="preview && !result"
        size="sm"
        variant="primary"
        :loading="busy === 'commit'"
        :disabled="!canCommit"
        @click="commit"
      >
        {{ t('compendiumCommitAction') }}
      </DfButton>
    </template>
  </DfModal>
</template>
