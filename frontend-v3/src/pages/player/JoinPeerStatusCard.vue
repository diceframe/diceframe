<script setup lang="ts">
import { computed } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import RelayStatusDetails from '@/components/common/RelayStatusDetails.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import { usePeerSessionStore } from '@/peer/store/peerSession'

const props = defineProps<{
  restoring: boolean
  slowHint: boolean
  errMsg: string
}>()

const emit = defineEmits<{
  retry: []
}>()

const { t } = useAppLocale()
const peerSession = usePeerSessionStore()

const showSelfProbe = computed(() =>
  peerSession.mode === 'hubless'
  && (
    props.slowHint
    || Boolean(props.errMsg)
    || Boolean(peerSession.diagnostic)
    || (peerSession.relayStatuses.length > 0 && peerSession.connectedRelayCount === 0)
  ),
)

const canRetry = computed(() =>
  !props.restoring
  && Boolean(props.errMsg)
  && peerSession.hasPersistedSession(),
)
</script>

<template>
  <div
    data-testid="join-peer-status-card"
    class="rounded-2xl border p-5 space-y-3 text-xs"
    :class="restoring
      ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/45 text-[var(--accent-strong)]'
      : 'border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)]/70 text-[var(--danger)]'"
  >
    <p v-if="restoring" class="font-medium">{{ t(`peerState_${peerSession.state}`) }}…</p>
    <p v-else class="font-medium leading-relaxed">{{ errMsg }}</p>

    <p v-if="restoring && slowHint" class="text-[var(--text-secondary)] leading-relaxed">
      {{ t('directConnectGuestSlowHint') }}
    </p>

    <RelayStatusDetails
      v-if="peerSession.mode === 'hubless' && (peerSession.relayStatuses.length || peerSession.activeRelays.length || peerSession.diagnostic || showSelfProbe)"
      :relay-statuses="peerSession.relayStatuses"
      :fallback-relays="peerSession.activeRelays"
      :selection-mode="peerSession.relaySelectionMode"
      :diagnostic="peerSession.diagnostic"
      :allow-self-probe="showSelfProbe"
    />

    <div v-if="canRetry" class="pt-1">
      <DfButton size="xs" variant="primary" data-testid="join-peer-retry-btn" @click="emit('retry')">
        <RefreshCw class="h-3 w-3" />
        <span>{{ t('directConnectHostRetryBtn') }}</span>
      </DfButton>
    </div>
  </div>
</template>
