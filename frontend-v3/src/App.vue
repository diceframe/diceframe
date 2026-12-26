<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import AppShell from '@/components/shell/AppShell.vue'
import GuestSessionBanner from '@/components/common/GuestSessionBanner.vue'
import FirstLaunchLanguageGate from '@/pages/auth/FirstLaunchLanguageGate.vue'
import UpdateApplyConfirmModal from '@/components/shell/UpdateApplyConfirmModal.vue'
import UpdateReadinessBanner from '@/components/shell/UpdateReadinessBanner.vue'
import DfToastHost from '@/components/ui/DfToastHost.vue'
import { hasStoredLocaleChoice } from '@/lib/i18n'
import { isGuestPlayRoute } from '@/router'

const route = useRoute()
const hideShell = computed(() => Boolean(route.meta.noShell) || isGuestPlayRoute(route))
const isPlayFullscreen = computed(() => hideShell.value && route.name === 'play')
const languageChosen = ref(hasStoredLocaleChoice())
</script>

<template>
  <FirstLaunchLanguageGate v-if="!languageChosen" @confirmed="languageChosen = true" />
  <template v-else>
    <div :class="isPlayFullscreen ? 'h-[100dvh] flex flex-col overflow-hidden' : ''">
      <UpdateReadinessBanner />
      <GuestSessionBanner />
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
