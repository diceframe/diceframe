<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ChevronDown, ChevronUp, Copy, RefreshCw, Settings, X } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { RoundFailureDiagnostic } from '@/api/types'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  gameKey: string
  failure?: RoundFailureDiagnostic | null
  isGm?: boolean
  readonly?: boolean
  submitting?: boolean
  hasSubmittedActions?: boolean
}>(), {
  failure: null,
  isGm: false,
  readonly: false,
  submitting: false,
  hasSubmittedActions: false,
})

const emit = defineEmits<{
  'retry-advance': []
}>()

const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const expanded = ref(false)
const dismissedId = ref('')

function storageKey(gk: string): string {
  return `df_dismissed_round_failure_${gk}`
}

function readDismissed(gk: string): string {
  if (!gk || typeof sessionStorage === 'undefined') return ''
  try {
    return sessionStorage.getItem(storageKey(gk)) || ''
  } catch {
    return ''
  }
}

watch(
  () => props.gameKey,
  (gk) => {
    dismissedId.value = readDismissed(gk)
    expanded.value = false
  },
  { immediate: true },
)

watch(
  () => [props.failure?.failure_id, props.failure?.message, props.failure?.occurred_at] as const,
  ([nextId, nextMsg, nextAt], [prevId, prevMsg, prevAt]) => {
    if (nextId !== prevId || nextMsg !== prevMsg || nextAt !== prevAt) {
      expanded.value = false
      if (!nextId && dismissedId.value === '__anonymous__') {
        dismissedId.value = ''
      }
    }
  },
)

const activeFailure = computed<RoundFailureDiagnostic | null>(() => {
  const f = props.failure
  if (!f || !f.message) return null
  const key = f.failure_id || '__anonymous__'
  if (dismissedId.value === key) return null
  return f
})

const stageLabel = computed(() => {
  const stage = activeFailure.value?.stage
  if (stage === 'check_planner') return t('roundFailureStageCheck')
  if (stage === 'rollback') return t('roundFailureStageRollback')
  return t('roundFailureStageNarration')
})

const bannerTitle = computed(() => {
  const f = activeFailure.value
  if (!f) return ''
  if (f.stage === 'check_planner') return t('roundFailureTitleCheck')
  if (f.rolled_back === false) return t('roundFailureTitlePostCommit')
  return t('roundFailureTitleNarration')
})

const formattedTime = computed(() => {
  const iso = activeFailure.value?.occurred_at
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
})

const hasDiagnostics = computed(() => {
  const f = activeFailure.value
  if (!f) return false
  return Boolean(
    f.provider
    || f.model
    || f.http_status
    || f.timeout_seconds
    || f.upstream_summary
    || f.error_code
    || (f.details && f.details.length > 0),
  )
})

const canRetryAdvance = computed(() => {
  const f = activeFailure.value
  return Boolean(props.isGm && !props.readonly && f?.rolled_back && props.hasSubmittedActions)
})

function dismiss() {
  const id = activeFailure.value?.failure_id || ''
  dismissedId.value = id || '__anonymous__'
  if (props.gameKey && id && typeof sessionStorage !== 'undefined') {
    try {
      sessionStorage.setItem(storageKey(props.gameKey), id)
    } catch { /* ignore */ }
  }
}

async function copyDiagnostics() {
  const f = activeFailure.value
  if (!f) return
  const lines = [
    `${t('roundFailureDiagStage')}: ${stageLabel.value}`,
    f.round ? `${t('roundFailureDiagRound')}: #${f.round}` : '',
    f.error_code ? `${t('roundFailureDiagCode')}: ${f.error_code}` : '',
    f.failure_reason ? `${t('roundFailureDiagReason')}: ${f.failure_reason}` : '',
    f.http_status ? `HTTP: ${f.http_status}` : '',
    f.timeout_seconds ? `${t('roundFailureDiagTimeout')}: ${f.timeout_seconds}s` : '',
    f.provider ? `${t('roundFailureDiagProvider')}: ${f.provider}` : '',
    f.model ? `${t('roundFailureDiagModel')}: ${f.model}` : '',
    f.occurred_at ? `${t('roundFailureDiagTime')}: ${f.occurred_at}` : '',
    `${t('roundFailureDiagMessage')}: ${f.message}`,
    f.upstream_summary ? `${t('roundFailureDiagUpstream')}: ${f.upstream_summary}` : '',
    ...(f.details && f.details.length ? [`${t('roundFailureDiagDetails')}: ${f.details.join('; ')}`] : []),
  ].filter(Boolean)
  const ok = await copyToClipboard(lines.join('\n'))
  if (ok) toast.success(t('roundFailureDiagCopied'))
  else toast.error(t('copyFailed'))
}
</script>

<template>
  <div
    v-if="activeFailure"
    class="shrink-0 px-4 md:px-6 pt-2.5"
    data-testid="play-round-failure-banner"
  >
    <div class="mx-auto w-full max-w-[840px]">
      <DfAlert variant="danger" :title="bannerTitle">
        <div class="space-y-2">
          <p class="text-[13px] text-[var(--text-primary)] leading-relaxed break-words">
            {{ activeFailure.message }}
          </p>
          <div class="flex flex-wrap items-center gap-1.5">
            <DfBadge variant="danger" size="sm">{{ stageLabel }}</DfBadge>
            <DfBadge v-if="activeFailure.round" variant="neutral" size="sm">
              {{ t('roundFailureRoundBadge', { round: activeFailure.round }) }}
            </DfBadge>
            <DfBadge v-if="activeFailure.http_status" variant="warning" size="sm">
              HTTP {{ activeFailure.http_status }}
            </DfBadge>
            <DfBadge v-if="activeFailure.timeout_seconds" variant="warning" size="sm">
              {{ t('roundFailureTimeoutBadge', { seconds: activeFailure.timeout_seconds }) }}
            </DfBadge>
            <DfBadge v-if="isGm && activeFailure.model" variant="neutral" size="sm">
              {{ activeFailure.model }}
            </DfBadge>
            <span v-if="formattedTime" class="text-[11.5px] text-[var(--text-muted)]">
              {{ formattedTime }}
            </span>
          </div>

          <div
            v-if="expanded && hasDiagnostics"
            data-testid="round-failure-details"
            class="mt-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/90 px-3 py-2.5 text-[12px] text-[var(--text-secondary)] space-y-1.5"
          >
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1">
              <p v-if="activeFailure.provider">
                <span class="text-[var(--text-muted)]">{{ t('roundFailureDiagProvider') }}:</span>
                <span class="ml-1 font-mono text-[var(--text-primary)]">{{ activeFailure.provider }}</span>
              </p>
              <p v-if="activeFailure.model">
                <span class="text-[var(--text-muted)]">{{ t('roundFailureDiagModel') }}:</span>
                <span class="ml-1 font-mono text-[var(--text-primary)]">{{ activeFailure.model }}</span>
              </p>
              <p v-if="activeFailure.http_status">
                <span class="text-[var(--text-muted)]">HTTP:</span>
                <span class="ml-1 font-mono text-[var(--text-primary)]">{{ activeFailure.http_status }}</span>
              </p>
              <p v-if="activeFailure.timeout_seconds">
                <span class="text-[var(--text-muted)]">{{ t('roundFailureDiagTimeout') }}:</span>
                <span class="ml-1 font-mono text-[var(--text-primary)]">{{ activeFailure.timeout_seconds }}s</span>
              </p>
              <p v-if="activeFailure.error_code">
                <span class="text-[var(--text-muted)]">{{ t('roundFailureDiagCode') }}:</span>
                <span class="ml-1 font-mono text-[var(--text-primary)]">{{ activeFailure.error_code }}</span>
              </p>
              <p v-if="activeFailure.failure_reason">
                <span class="text-[var(--text-muted)]">{{ t('roundFailureDiagReason') }}:</span>
                <span class="ml-1 font-mono text-[var(--text-primary)]">{{ activeFailure.failure_reason }}</span>
              </p>
            </div>
            <p v-if="activeFailure.upstream_summary" class="break-words">
              <span class="text-[var(--text-muted)]">{{ t('roundFailureDiagUpstream') }}:</span>
              <span class="ml-1 font-mono text-[var(--text-primary)]">{{ activeFailure.upstream_summary }}</span>
            </p>
            <ul v-if="activeFailure.details && activeFailure.details.length" class="list-disc pl-4 space-y-0.5">
              <li v-for="(item, idx) in activeFailure.details" :key="idx" class="break-words">{{ item }}</li>
            </ul>
            <div class="pt-1 flex items-center gap-2">
              <DfButton size="xs" variant="outline" data-testid="round-failure-copy-btn" @click="copyDiagnostics">
                <Copy class="h-3.5 w-3.5" />
                <span>{{ t('roundFailureCopyDiag') }}</span>
              </DfButton>
            </div>
          </div>
        </div>

        <template #action>
          <DfButton
            v-if="hasDiagnostics"
            size="xs"
            variant="outline"
            :aria-expanded="expanded"
            data-testid="round-failure-toggle-details"
            @click="expanded = !expanded"
          >
            <ChevronUp v-if="expanded" class="h-3.5 w-3.5" />
            <ChevronDown v-else class="h-3.5 w-3.5" />
            <span>{{ expanded ? t('roundFailureHideDetails') : t('roundFailureShowDetails') }}</span>
          </DfButton>
          <DfButton
            v-if="canRetryAdvance"
            size="xs"
            variant="accent-soft"
            :loading="submitting"
            data-testid="round-failure-retry-btn"
            @click="emit('retry-advance')"
          >
            <RefreshCw class="h-3.5 w-3.5" />
            <span>{{ t('roundFailureRetryAdvance') }}</span>
          </DfButton>
          <DfButton
            v-if="isGm && !readonly"
            size="xs"
            variant="outline"
            data-testid="round-failure-settings-btn"
            @click="router.push('/settings')"
          >
            <Settings class="h-3.5 w-3.5" />
            <span>{{ t('roundFailureOpenSettings') }}</span>
          </DfButton>
          <DfButton
            size="xs"
            variant="ghost"
            :aria-label="t('close')"
            data-testid="round-failure-dismiss-btn"
            @click="dismiss"
          >
            <X class="h-3.5 w-3.5" />
          </DfButton>
        </template>
      </DfAlert>
    </div>
  </div>
</template>
