<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { AlertTriangle, Check, Copy, Radio, Search } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { formatRelayHost, selectHealthyRelays } from '@/peer/hubless/relayProbe'
import type { HublessDiagnosticEvent, RelaySocketStatus } from '@/peer/hubless/trysteroAdapter'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  relayStatuses: RelaySocketStatus[]
  fallbackRelays?: string[]
  selectionMode?: 'auto' | 'custom' | 'default'
  diagnostic?: HublessDiagnosticEvent | null
  allowSelfProbe?: boolean
}>(), {
  fallbackRelays: () => [],
  selectionMode: 'default',
  diagnostic: null,
  allowSelfProbe: false,
})

const { t } = useAppLocale()
const toast = useToastStore()

const copiedLive = ref(false)
const selfProbing = ref(false)
const selfProbedDone = ref(false)
const selfProbedRelays = ref<string[]>([])
const copiedSelfProbe = ref(false)
let probeAbort: AbortController | null = null
let copiedLiveTimer: ReturnType<typeof globalThis.setTimeout> | null = null
let copiedProbeTimer: ReturnType<typeof globalThis.setTimeout> | null = null

const effectiveStatuses = computed<RelaySocketStatus[]>(() => {
  if (props.relayStatuses.length) return props.relayStatuses
  return props.fallbackRelays.map(url => ({ url, state: 'connecting' as const }))
})

const hasLiveTelemetry = computed(() => props.relayStatuses.length > 0)
const openRelays = computed(() => effectiveStatuses.value.filter(r => r.state === 'open'))
const connectingCount = computed(() => effectiveStatuses.value.filter(r => r.state === 'connecting').length)

const dotClass = computed(() => {
  if (!hasLiveTelemetry.value) return 'bg-[var(--accent-strong)]'
  if (openRelays.value.length >= 2) return 'bg-[var(--success)]'
  if (openRelays.value.length === 1 || connectingCount.value > 0) return 'bg-[var(--warning)]'
  return 'bg-[var(--danger)]'
})

const summaryText = computed(() => {
  const total = effectiveStatuses.value.length
  if (hasLiveTelemetry.value) {
    return t('directConnectRelayLiveSummary', { open: openRelays.value.length, total })
  }
  return props.selectionMode === 'custom'
    ? t('directConnectRelayCustomStatus', { count: total })
    : t('directConnectRelayAutoStatus', { count: total })
})

const diagnosticText = computed(() => {
  if (!props.diagnostic) return ''
  if (props.diagnostic.code === 'peer_connect_failed') {
    return props.diagnostic.turnConfigured
      ? t('directConnectNatFailedWithTurn')
      : t('directConnectNatFailedHint')
  }
  return t('directConnectHandshakeFailedHint')
})

function stateBadgeClass(state: RelaySocketStatus['state']): string {
  if (state === 'open') return 'bg-[var(--success)]'
  if (state === 'connecting') return 'bg-[var(--warning)]'
  return 'bg-[var(--danger)]'
}

function stateLabel(state: RelaySocketStatus['state']): string {
  if (state === 'open') return t('directConnectRelayStateOpen')
  if (state === 'connecting') return t('directConnectRelayStateConnecting')
  return t('directConnectRelayStateClosed')
}

async function copyConnectedRelays() {
  const urls = openRelays.value.map(r => r.url)
  if (!urls.length) return
  if (await copyToClipboard(urls.join(', '))) {
    copiedLive.value = true
    toast.success(t('directConnectRelaysCopied'))
    if (copiedLiveTimer !== null) globalThis.clearTimeout(copiedLiveTimer)
    copiedLiveTimer = globalThis.setTimeout(() => { copiedLive.value = false; copiedLiveTimer = null }, 1800)
  }
}

async function runSelfProbe() {
  if (selfProbing.value) return
  probeAbort?.abort()
  probeAbort = new AbortController()
  selfProbing.value = true
  selfProbedDone.value = false
  selfProbedRelays.value = []
  try {
    const res = await selectHealthyRelays({ signal: probeAbort.signal })
    selfProbedRelays.value = res.relays
    selfProbedDone.value = true
  } catch (err) {
    if (!(err instanceof Error && err.name === 'AbortError')) {
      selfProbedDone.value = true
    }
  } finally {
    selfProbing.value = false
  }
}

async function copySelfProbedRelays() {
  if (!selfProbedRelays.value.length) return
  if (await copyToClipboard(selfProbedRelays.value.join(', '))) {
    copiedSelfProbe.value = true
    toast.success(t('directConnectRelaysCopied'))
    if (copiedProbeTimer !== null) globalThis.clearTimeout(copiedProbeTimer)
    copiedProbeTimer = globalThis.setTimeout(() => { copiedSelfProbe.value = false; copiedProbeTimer = null }, 1800)
  }
}

onBeforeUnmount(() => {
  probeAbort?.abort()
  probeAbort = null
  if (copiedLiveTimer !== null) globalThis.clearTimeout(copiedLiveTimer)
  if (copiedProbeTimer !== null) globalThis.clearTimeout(copiedProbeTimer)
})
</script>

<template>
  <div data-testid="direct-connect-relay-status" class="space-y-2 text-[11px]">
    <div
      v-if="diagnosticText"
      data-testid="direct-connect-nat-diagnostic"
      class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[color-mix(in_srgb,var(--warning)_12%,var(--bg-surface-2))] px-3 py-2 text-[var(--text-primary)] flex items-start gap-2"
      role="status"
    >
      <AlertTriangle class="h-3.5 w-3.5 text-[var(--warning)] shrink-0 mt-0.5" />
      <span class="leading-relaxed">{{ diagnosticText }}</span>
    </div>

    <details
      v-if="effectiveStatuses.length"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2"
    >
      <summary class="cursor-pointer select-none flex items-center justify-between gap-2 text-[var(--text-secondary)]">
        <span class="flex items-center gap-1.5 min-w-0">
          <span class="h-2 w-2 rounded-full shrink-0" :class="dotClass" />
          <Radio class="h-3 w-3 shrink-0 opacity-75" />
          <span class="truncate">{{ summaryText }}</span>
        </span>
        <span class="text-[10px] text-[var(--text-muted)] shrink-0">{{ t('directConnectViewRelays') }}</span>
      </summary>

      <div class="mt-2 pt-2 border-t border-[var(--border-subtle)] space-y-2">
        <div class="flex flex-wrap gap-1.5">
          <span
            v-for="item in effectiveStatuses"
            :key="item.url"
            data-testid="relay-status-pill"
            :data-relay-state="item.state"
            class="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-0.5 text-[10px] text-[var(--text-secondary)]"
            :title="`${item.url} (${stateLabel(item.state)})`"
          >
            <span class="h-1.5 w-1.5 rounded-full shrink-0" :class="stateBadgeClass(item.state)" />
            <span class="font-mono">{{ formatRelayHost(item.url) }}</span>
          </span>
        </div>

        <div v-if="openRelays.length" class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-[10px] text-[var(--text-muted)]">{{ t('directConnectRelayCopyHint') }}</span>
          <DfButton
            size="xs"
            variant="outline"
            data-testid="relay-copy-open-btn"
            @click="copyConnectedRelays"
          >
            <Check v-if="copiedLive" class="h-3 w-3" />
            <Copy v-else class="h-3 w-3" />
            <span>{{ copiedLive ? t('copied') : t('directConnectCopyOpenRelays') }}</span>
          </DfButton>
        </div>
      </div>
    </details>

    <div
      v-if="allowSelfProbe"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 px-3 py-2 space-y-2"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-[var(--text-secondary)]">{{ t('directConnectSelfProbeHint') }}</span>
        <DfButton
          size="xs"
          variant="outline"
          :loading="selfProbing"
          data-testid="relay-self-probe-btn"
          @click="runSelfProbe"
        >
          <Search class="h-3 w-3" />
          <span>{{ selfProbing ? t('directConnectProbingRelays') : t('directConnectSelfProbeBtn') }}</span>
        </DfButton>
      </div>

      <template v-if="selfProbedDone">
        <div v-if="selfProbedRelays.length" class="space-y-1.5">
          <div class="flex flex-wrap gap-1.5">
            <span
              v-for="url in selfProbedRelays"
              :key="url"
              data-testid="relay-self-probe-item"
              class="inline-flex items-center gap-1 rounded-full bg-[var(--success-soft)] px-2 py-0.5 font-mono text-[10px] text-[var(--success)]"
            >
              {{ formatRelayHost(url) }}
            </span>
          </div>
          <DfButton
            size="xs"
            variant="primary"
            data-testid="relay-self-probe-copy"
            @click="copySelfProbedRelays"
          >
            <Check v-if="copiedSelfProbe" class="h-3 w-3" />
            <Copy v-else class="h-3 w-3" />
            <span>{{ copiedSelfProbe ? t('copied') : t('directConnectSelfProbeCopyBtn') }}</span>
          </DfButton>
        </div>
        <p v-else data-testid="relay-self-probe-empty" class="text-[var(--danger)] leading-relaxed">
          {{ t('directConnectSelfProbeNone') }}
        </p>
      </template>
    </div>
  </div>
</template>
