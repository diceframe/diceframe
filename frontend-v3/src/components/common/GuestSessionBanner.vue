<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowLeft, Globe, PlugZap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useGuestRelaySessionRef } from '@/features/peer/guestSession'
import { leaveGuestRelaySession } from '@/features/peer/guestRelayApi'
import { useAppLocale } from '@/lib/i18n'
import { usePeerSessionStore } from '@/peer/store/peerSession'

const router = useRouter()
const { t } = useAppLocale()
const relaySession = useGuestRelaySessionRef()
const peerSession = usePeerSessionStore()

const isP2pGuest = computed(() =>
  !peerSession.isHost
  && (peerSession.state === 'connected' || peerSession.state === 'connecting' || peerSession.state === 'waiting')
  && Boolean(peerSession.gameKey),
)

const visible = computed(() => Boolean(relaySession.value) || isP2pGuest.value)

const roomLabel = computed(() => {
  if (relaySession.value) return relaySession.value.worldName || relaySession.value.gameKey
  return peerSession.gameTitle || peerSession.gameKey
})

const hostLabel = computed(() => {
  if (relaySession.value) return relaySession.value.remoteOrigin
  return peerSession.mode === 'manual' ? t('directConnectManualTag') : t('directConnectHublessTag')
})

async function returnToLocalLobby() {
  if (relaySession.value) {
    await leaveGuestRelaySession()
  }
  if (isP2pGuest.value) {
    peerSession.reset()
  }
  await router.push('/overview')
}
</script>

<template>
  <div
    v-if="visible"
    data-testid="guest-session-banner"
    class="sticky top-0 z-50 border-b border-[var(--accent-border)] bg-[color-mix(in_srgb,var(--bg-surface-2)_94%,var(--accent)_6%)] backdrop-blur-md px-3 py-1.5 text-xs"
    role="status"
  >
    <div class="mx-auto max-w-[1440px] flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0">
        <span class="inline-flex items-center gap-1 rounded-full bg-[var(--accent-soft)] px-2 py-0.5 font-semibold text-[var(--accent-strong)] shrink-0">
          <Globe v-if="relaySession" class="h-3 w-3" />
          <PlugZap v-else class="h-3 w-3" />
          <span>{{ t('guestModeBannerBadge') }}</span>
        </span>
        <span class="font-medium text-[var(--text-primary)] truncate">{{ roomLabel }}</span>
        <span class="hidden sm:inline font-mono text-[11px] text-[var(--text-muted)] truncate">
          · {{ hostLabel }}
        </span>
      </div>
      <DfButton
        data-testid="guest-return-local-lobby"
        size="xs"
        variant="outline"
        @click="returnToLocalLobby"
      >
        <ArrowLeft class="h-3 w-3" />
        <span>{{ t('guestModeReturnLocalLobby') }}</span>
      </DfButton>
    </div>
  </div>
</template>
