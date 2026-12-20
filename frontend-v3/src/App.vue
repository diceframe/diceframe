<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import AppShell from '@/components/shell/AppShell.vue'
import UpdateReadinessBanner from '@/components/shell/UpdateReadinessBanner.vue'
import DfToastHost from '@/components/ui/DfToastHost.vue'
import { isGuestPlayRoute } from '@/router'

const route = useRoute()
const hideShell = computed(() => Boolean(route.meta.noShell) || isGuestPlayRoute(route))
</script>

<template>
  <UpdateReadinessBanner />
  <RouterView v-if="hideShell" v-slot="{ Component }">
    <KeepAlive :include="['PlayPage']">
      <component :is="Component" />
    </KeepAlive>
  </RouterView>
  <AppShell v-else>
    <RouterView v-slot="{ Component }">
      <KeepAlive :include="['OverviewPage', 'PlayPage']">
        <component :is="Component" />
      </KeepAlive>
    </RouterView>
  </AppShell>
  <DfToastHost />
</template>
