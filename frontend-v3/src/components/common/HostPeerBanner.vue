<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, ArrowRight, PlugZap, RefreshCw, Unplug } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { api } from '@/api/client'
import { useGuestRelaySessionRef } from '@/features/peer/guestSession'
import { useAppLocale } from '@/lib/i18n'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { isPublicRoute } from '@/router'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()
const peerSession = usePeerSessionStore()
const guestRelay = useGuestRelaySessionRef()

const hiddenOnCurrentRoute = computed(() =>
  Boolean(guestRelay.value) || isPublicRoute(route) || route.name === 'peer',
)

const isLiveHost = computed(() =>
  !hiddenOnCurrentRoute.value
  && peerSession.isHost
  && Boolean(peerSession.gameKey)
  && peerSession.state !== 'idle'
  && peerSession.state !== 'closed'
  && peerSession.state !== 'error',
)

const showRestoreBanner = computed(() =>
  !hiddenOnCurrentRoute.value && !isLiveHost.value && Boolean(peerSession.pendingHostRestore),
)

const activeGameKey = computed(() =>
  isLiveHost.value ? peerSession.gameKey : (peerSession.pendingHostRestore?.gameKey || ''),
)

const roomLabel = computed(() => {
  if (isLiveHost.value) return peerSession.gameTitle || peerSession.gameKey
  return peerSession.pendingHostRestore?.gameTitle || peerSession.pendingHostRestore?.gameKey || ''
})

const connectedCount = computed(() =>
  Object.values(peerSession.peerStates).filter(s => s === 'connected').length,
)

const totalSeats = computed(() =>
  Math.max(1, Object.keys(peerSession.peerStates).length),
)

const isOnHostedGame = computed(() =>
  route.name === 'play' && String(route.query.game || '') === activeGameKey.value,
)

function goToHostedGame() {
  if (!activeGameKey.value) return
  void router.push({ name: 'play', query: { game: activeGameKey.value } })
}

function retryHostRoom() {
  if (!peerSession.retryHostRestore(api)) {
    toast.info(t('peerRoomGone'))
  }
}

async function endHostRoom() {
  if (isLiveHost.value && connectedCount.value > 0) {
    const ok = await toast.confirm({
      title: t('directConnectEndRoom'),
      content: t('directConnectHostEndConfirm', { count: connectedCount.value }),
    })
    if (!ok) return
  }
  peerSession.reset()
  toast.info(t('directConnectRoomEnded'))
}
</script>

<template>
  <div
    v-if="isLiveHost"
    data-testid="host-peer-banner"
    class="relative z-[var(--z-sticky,20)] shrink-0 border-b border-[var(--accent-border)] bg-[color-mix(in_srgb,var(--bg-surface-2)_94%,var(--success)_6%)] backdrop-blur-md px-3 py-1.5 text-xs"
    role="status"
  >
    <div class="mx-auto max-w-[1440px] flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0">
        <span class="inline-flex items-center gap-1 rounded-full bg-[var(--success-soft)] px-2 py-0.5 font-semibold text-[var(--success)] shrink-0">
          <PlugZap class="h-3 w-3" />
          <span>{{ t('directConnectHostBannerLive') }}</span>
        </span>
        <span class="font-medium text-[var(--text-primary)] truncate">{{ roomLabel }}</span>
        <span class="text-[11px] text-[var(--text-secondary)] shrink-0">
          · {{ t('directConnectHostBannerSeats', { connected: connectedCount, total: totalSeats }) }}
        </span>
        <span
          v-if="peerSession.mode === 'hubless' && peerSession.relayStatuses.length"
          data-testid="host-banner-relay-count"
          class="hidden sm:inline text-[11px] text-[var(--text-muted)] shrink-0"
        >
          · {{ t('directConnectHostBannerRelays', { open: peerSession.connectedRelayCount, total: peerSession.relayStatuses.length }) }}
        </span>
      </div>
      <div class="flex items-center gap-1.5 shrink-0">
        <DfButton
          v-if="!isOnHostedGame"
          data-testid="host-peer-goto-game"
          size="xs"
          variant="outline"
          @click="goToHostedGame"
        >
          <span>{{ t('directConnectHostBackToGame') }}</span>
          <ArrowRight class="h-3 w-3" />
        </DfButton>
        <DfButton
          data-testid="host-peer-end-btn"
          size="xs"
          variant="ghost"
          @click="endHostRoom"
        >
          <Unplug class="h-3 w-3 text-[var(--danger)]" />
          <span>{{ t('directConnectEndRoom') }}</span>
        </DfButton>
      </div>
    </div>
  </div>

  <div
    v-else-if="showRestoreBanner"
    data-testid="host-peer-restore-banner"
    class="relative z-[var(--z-sticky,20)] shrink-0 border-b border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[color-mix(in_srgb,var(--bg-surface-2)_92%,var(--warning)_8%)] backdrop-blur-md px-3 py-1.5 text-xs"
    role="alert"
  >
    <div class="mx-auto max-w-[1440px] flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0">
        <AlertTriangle class="h-3.5 w-3.5 text-[var(--warning)] shrink-0" />
        <span class="font-semibold text-[var(--text-primary)] truncate">
          {{ t('directConnectHostBannerOffline', { room: roomLabel }) }}
        </span>
      </div>
      <div class="flex items-center gap-1.5 shrink-0">
        <DfButton
          data-testid="host-peer-retry-btn"
          size="xs"
          variant="primary"
          :loading="peerSession.restoringHost"
          @click="retryHostRoom"
        >
          <RefreshCw class="h-3 w-3" />
          <span>{{ t('directConnectHostRetryBtn') }}</span>
        </DfButton>
        <DfButton
          data-testid="host-peer-dismiss-btn"
          size="xs"
          variant="outline"
          @click="endHostRoom"
        >
          <span>{{ t('directConnectEndRoom') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
