<script setup lang="ts">
import { computed } from 'vue'
import { ArrowLeft, RefreshCw } from 'lucide-vue-next'
import RelayStatusDetails from '@/components/common/RelayStatusDetails.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { readLastPeerMode } from '@/peer/store/peerSessionStorage'

const props = defineProps<{
  gameKey: string
  restoring: boolean
  slowHint: boolean
  errMsg: string
}>()

const emit = defineEmits<{
  retry: []
  back: []
}>()

const { t } = useAppLocale()
const peerSession = usePeerSessionStore()

const isHublessContext = computed(() =>
  peerSession.mode === 'hubless' || readLastPeerMode() === 'hubless',
)

const displayRelays = computed(() =>
  peerSession.activeRelays.length ? peerSession.activeRelays : peerSession.lastRelays,
)

const showSelfProbe = computed(() =>
  isHublessContext.value
  && (
    props.slowHint
    || Boolean(props.errMsg)
    || Boolean(peerSession.diagnostic)
    || (peerSession.relayStatuses.length > 0 && peerSession.connectedRelayCount === 0)
  ),
)

const canRetry = computed(() => {
  // Touch reactive state so persistence re-evaluates after session transitions.
  void peerSession.state
  if (props.restoring || !props.errMsg) return false
  const saved = peerSession.peekPersistedSession()
  if (!saved || saved.isHost || saved.mode === 'manual') return false
  const key = props.gameKey.trim()
  return !key || saved.gameKey === key
})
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
      v-if="isHublessContext && (peerSession.relayStatuses.length || displayRelays.length || peerSession.diagnostic || showSelfProbe)"
      :relay-statuses="peerSession.relayStatuses"
      :fallback-relays="displayRelays"
      :selection-mode="peerSession.relaySelectionMode"
      :diagnostic="peerSession.diagnostic"
      :allow-self-probe="showSelfProbe"
    />

    <div v-if="!restoring && errMsg" class="flex flex-wrap items-center gap-2 pt-1">
      <DfButton v-if="canRetry" size="xs" variant="primary" data-testid="join-peer-retry-btn" @click="emit('retry')">
        <RefreshCw class="h-3 w-3" />
        <span>{{ t('directConnectHostRetryBtn') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" data-testid="join-peer-back-btn" @click="emit('back')">
        <ArrowLeft class="h-3 w-3" />
        <span>{{ t('guestModeReturnLocalLobby') }}</span>
      </DfButton>
    </div>
  </div>
</template>
