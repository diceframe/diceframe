<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppShell from '@/components/shell/AppShell.vue'
import GuestSessionBanner from '@/components/common/GuestSessionBanner.vue'
import HostPeerBanner from '@/components/common/HostPeerBanner.vue'
import FirstLaunchLanguageGate from '@/pages/auth/FirstLaunchLanguageGate.vue'
import UpdateApplyConfirmModal from '@/components/shell/UpdateApplyConfirmModal.vue'
import UpdateReadinessBanner from '@/components/shell/UpdateReadinessBanner.vue'
import DfToastHost from '@/components/ui/DfToastHost.vue'
import { api } from '@/api/client'
import { activeGuestRelaySession } from '@/features/peer/guestSession'
import { hasStoredLocaleChoice } from '@/lib/i18n'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { isGuestPlayRoute } from '@/router'

const route = useRoute()
const router = useRouter()
const peerSession = usePeerSessionStore()
const hideShell = computed(() => Boolean(route.meta.noShell) || isGuestPlayRoute(route))
const isPlayFullscreen = computed(() => hideShell.value && route.name === 'play')
const languageChosen = ref(hasStoredLocaleChoice())
let unmounted = false

onMounted(async () => {
  await router.isReady()
  if (unmounted) return
  const current = router.currentRoute.value
  const isGuestContext = Boolean(
    current.name === 'join'
    || current.query.peer === '1'
    || current.query.share === '1'
    || current.query.share === 'true'
    || current.query.share === 'yes'
    || activeGuestRelaySession(),
  )
  if (!isGuestContext) {
    peerSession.restoreHostOnStartup(api)
  }
})

onBeforeUnmount(() => {
  unmounted = true
})
</script>

<template>
  <FirstLaunchLanguageGate v-if="!languageChosen" @confirmed="languageChosen = true" />
  <template v-else>
    <div :class="isPlayFullscreen ? 'h-[100dvh] flex flex-col overflow-hidden' : ''">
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
