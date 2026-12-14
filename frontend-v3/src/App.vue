<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import AppShell from '@/components/shell/AppShell.vue'
import DfToastHost from '@/components/ui/DfToastHost.vue'

const route = useRoute()
const hideShell = computed(() => Boolean(route.meta.noShell))
</script>

<template>
  <RouterView v-if="hideShell" />
  <AppShell v-else>
    <RouterView v-slot="{ Component }">
      <KeepAlive :include="['OverviewPage', 'PlayPage']">
        <component :is="Component" />
      </KeepAlive>
    </RouterView>
  </AppShell>
  <DfToastHost />
</template>
