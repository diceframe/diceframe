<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { History, RotateCcw, Undo2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import {
  lorebookApi,
  type ContentRecoveryApproval,
  type ContentRecoveryOperation,
} from '@/api/modules/lorebook'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { recoveryStatusKey } from './lorebookHelpers'

const props = withDefaults(defineProps<{ open?: boolean }>(), { open: false })
const emit = defineEmits<{ close: []; changed: [] }>()

const { t } = useAppLocale()
const toast = useToastStore()

const operations = ref<ContentRecoveryOperation[]>([])
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const approval = ref<ContentRecoveryApproval | null>(null)
let epoch = 0

async function load() {
  const token = ++epoch
  loading.value = true
  busy.value = false
  error.value = ''
  approval.value = null
  operations.value = []
  try {
    const res = await lorebookApi.listContentOperations()
    if (token !== epoch || !props.open) return
    if (!res.ok) throw new Error(res.error || t('loreRecoveryLoadFailed'))
    operations.value = res.operations || []
  } catch (cause) {
    if (token === epoch && props.open) error.value = errorMessage(cause)
  } finally {
    if (token === epoch) loading.value = false
  }
}

async function cancelStalePlan(sessionId: string, approvalData?: Omit<ContentRecoveryApproval, 'session_id'>) {
  if (!sessionId || !approvalData) return
  await lorebookApi.confirmContentRecovery({
    session_id: sessionId,
    approval_id: approvalData.approval_id,
    plan_digest: approvalData.plan_digest,
    approved: false,
  }).catch(() => undefined)
}

async function plan(
  operation: ContentRecoveryOperation,
  action: 'undo_content_operation' | 'restore_content_operation',
) {
  if (busy.value) return
  const token = ++epoch
  busy.value = true
  error.value = ''
  try {
    const res = await lorebookApi.planContentRecovery(action, operation.operation_id)
    if (token !== epoch || !props.open) {
      if (res.ok) await cancelStalePlan(res.session_id, res.approval)
      return
    }
    if (!res.ok) throw new Error(res.error || t('loreRecoveryPlanFailed'))
    approval.value = { ...res.approval, session_id: res.session_id }
  } catch (cause) {
    if (token === epoch && props.open) error.value = errorMessage(cause)
  } finally {
    if (token === epoch) busy.value = false
  }
}

async function confirm(approved: boolean) {
  if (!approval.value || busy.value) return
  const token = epoch
  busy.value = true
  error.value = ''
  const current = approval.value
  try {
    const res = await lorebookApi.confirmContentRecovery({
      session_id: current.session_id,
      approval_id: current.approval_id,
      plan_digest: current.plan_digest,
      approved,
    })
    if (token !== epoch || !props.open) return
    if (!res.ok || res.result?.ok === false) {
      throw new Error(res.result?.error || t('loreRecoveryConfirmFailed'))
    }
    if (approved) {
      toast.success(t('loreRecoveryDone'))
      emit('changed')
      emit('close')
    } else {
      approval.value = null
      emit('close')
    }
  } catch (cause) {
    if (token === epoch && props.open) error.value = errorMessage(cause)
  } finally {
    if (token === epoch) busy.value = false
  }
}

function handleClose() {
  if (busy.value) return
  if (approval.value) {
    void confirm(false)
  } else {
    emit('close')
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      approval.value = null
      void load()
    } else {
      epoch += 1
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  epoch += 1
})
</script>

<template>
  <DfModal :open="open" :title="t('loreRecoveryTitle')" width="max-w-xl" @close="handleClose">
    <div class="space-y-3 text-xs" aria-live="polite">
      <p v-if="loading" class="py-6 text-center text-[var(--text-muted)]">{{ t('loading') }}</p>

      <div v-else-if="approval" class="space-y-3 rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-4">
        <div class="flex items-center gap-2 text-sm font-semibold text-[var(--accent-strong)]">
          <History class="h-4 w-4" />
          <span>{{ t('loreRecoveryPreviewTitle') }}</span>
        </div>
        <p v-if="error" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[var(--danger)]">{{ error }}</p>
        <p class="text-[13px] font-semibold text-[var(--text-primary)]">{{ approval.preview.target_name }}</p>
        <p v-if="approval.preview.target_count !== undefined" class="text-[var(--text-muted)]">
          {{ t('loreRecoveryCount', { count: approval.preview.target_count }) }}
        </p>
        <p v-if="approval.preview.recovery_hint" class="text-[var(--text-secondary)]">
          {{ approval.preview.recovery_hint }}
        </p>
      </div>

      <div v-else-if="error" class="space-y-2 rounded-xl border border-[var(--danger)]/35 bg-[var(--danger-soft)] p-3.5">
        <p class="text-[var(--danger)]">{{ t('loreRecoveryLoadFailed') }}: {{ error }}</p>
        <DfButton size="xs" variant="outline" :disabled="busy" @click="load">{{ t('retry') }}</DfButton>
      </div>

      <p v-else-if="!operations.length" class="py-8 text-center text-[var(--text-muted)]">
        {{ t('loreRecoveryEmpty') }}
      </p>

      <ul v-else class="space-y-2 max-h-[52vh] overflow-y-auto pr-1">
        <li
          v-for="op in operations"
          :key="op.operation_id"
          class="flex flex-col sm:flex-row sm:items-start justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3"
        >
          <div class="min-w-0 space-y-1">
            <strong class="block text-[13px] text-[var(--text-primary)]">{{ op.label }}</strong>
            <span class="block text-[11px] text-[var(--text-muted)]">
              {{ op.target_name }} · {{ t('loreRecoveryCount', { count: op.target_count }) }} · {{ t(recoveryStatusKey(op.status)) }}
            </span>
            <p v-if="op.status === 'prepared'" class="text-[11px] text-[var(--warning)]">
              {{ t('loreRecoveryPreparedHint') }}
            </p>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <DfButton
              v-if="op.status !== 'prepared' && op.can_undo"
              size="xs"
              variant="outline"
              :disabled="busy"
              @click="plan(op, 'undo_content_operation')"
            >
              <Undo2 class="h-3.5 w-3.5" />
              <span>{{ t('loreRecoveryUndo') }}</span>
            </DfButton>
            <DfButton
              v-if="op.status !== 'prepared' && op.can_restore"
              size="xs"
              variant="primary"
              :disabled="busy"
              @click="plan(op, 'restore_content_operation')"
            >
              <RotateCcw class="h-3.5 w-3.5" />
              <span>{{ t('loreRecoveryRestore') }}</span>
            </DfButton>
          </div>
        </li>
      </ul>
    </div>

    <template #footer>
      <template v-if="approval">
        <DfButton variant="ghost" :disabled="busy" @click="confirm(false)">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="busy" @click="confirm(true)">{{ t('confirm') }}</DfButton>
      </template>
      <DfButton v-else variant="ghost" :disabled="busy" @click="handleClose">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
