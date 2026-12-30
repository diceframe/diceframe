<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppShell from '@/components/shell/AppShell.vue'
import GuestSessionBanner from '@/components/common/GuestSessionBanner.vue'
import HostPeerBanner from '@/components/common/HostPeerBanner.vue'
import FirstLaunchLanguageGate from '@/pages/auth/FirstLaunchLanguageGate.vue'
import UpdateApplyConfirmModal from '@/components/shell/UpdateApplyConfirmModal.vue'
import UpdateReadinessBanner from '@/components/shell/UpdateReadinessBanner.vue'
import DfToastHost from '@/components/ui/DfToastHost.vue'
import { api, checkOwnerAccess } from '@/api/client'
import { activeGuestRelaySession } from '@/features/peer/guestSession'
import { hasStoredLocaleChoice } from '@/lib/i18n'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { isGuestPlayRoute, isPublicRoute } from '@/router'

const route = useRoute()
const router = useRouter()
const peerSession = usePeerSessionStore()
const hideShell = computed(() => Boolean(route.meta.noShell) || isGuestPlayRoute(route))
// Full-bleed noShell views (Play, Town lobby/play) size themselves with height: 100%
// inside the shellless wrapper, so that wrapper must have a definite viewport height.
const isPlayFullscreen = computed(() => hideShell.value && (
  route.name === 'play' || route.name === 'town-play' || route.name === 'town-lobby'
))
const languageChosen = ref(hasStoredLocaleChoice())
let unmounted = false
let restoreCheckInFlight = false
let hostRestoreChecked = false

async function maybeRestoreHostRoom() {
  if (unmounted || hostRestoreChecked || restoreCheckInFlight || !languageChosen.value) return
  await router.isReady()
  if (unmounted || hostRestoreChecked || restoreCheckInFlight) return
  const current = router.currentRoute.value
  if (isPublicRoute(current) || current.name === 'peer' || activeGuestRelaySession()) return
  const saved = peerSession.peekPersistedSession()
  if (!saved || !saved.isHost || saved.mode === 'manual') {
    hostRestoreChecked = true
    return
  }
  restoreCheckInFlight = true
  try {
    const access = await checkOwnerAccess()
    if (unmounted || access !== 'allowed') return
    hostRestoreChecked = true
    peerSession.restoreHostOnStartup(api)
  } finally {
    restoreCheckInFlight = false
  }
}

watch(() => [languageChosen.value, route.fullPath] as const, () => {
  void maybeRestoreHostRoom()
})

onMounted(() => {
  void maybeRestoreHostRoom()
})

onBeforeUnmount(() => {
  unmounted = true
})
</script>

<template>
  <FirstLaunchLanguageGate v-if="!languageChosen" @confirmed="languageChosen = true" />
  <template v-else>
    <div :class="isPlayFullscreen ? 'h-[100dvh] flex flex-col overflow-hidden' : (!hideShell ? 'h-[var(--app-h,100vh)] flex flex-col overflow-hidden' : '')">
      <UpdateReadinessBanner />
      <GuestSessionBanner />
      <HostPeerBanner />
      <div v-if="hideShell" :class="isPlayFullscreen ? 'flex-1 min-h-0 flex flex-col overflow-hidden' : ''">
        <RouterView v-slot="{ Component }">
          <KeepAlive :include="['PlayPage']">
            <component :is="Component" />
          </KeepAlive>
        </RouterView>
      </div>
      <AppShell v-else>
        <RouterView v-slot="{ Component }">
          <KeepAlive :include="['OverviewPage', 'PlayPage']">
            <component :is="Component" />
          </KeepAlive>
        </RouterView>
      </AppShell>
    </div>
    <UpdateApplyConfirmModal />
    <DfToastHost />
  </template>
</template>
