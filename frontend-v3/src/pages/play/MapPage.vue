<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft } from 'lucide-vue-next'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfButton from '@/components/ui/DfButton.vue'
import MapGraphPanel from './MapGraphPanel.vue'
import { getCurrentGameKey } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()

const gameKey = computed(() => String(route.query.game || getCurrentGameKey() || ''))
</script>

<template>
  <DfPageShell :title="t('sceneTabLocations')" eyebrow="WORLD ATLAS" :subtitle="gameKey || t('chooseSavePrompt')">
    <template #actions>
      <DfButton size="sm" variant="outline" @click="router.push({ name: 'play', query: gameKey ? { game: gameKey } : undefined })">
        <ArrowLeft class="h-3.5 w-3.5" />
        <span>{{ t('backToStory') }}</span>
      </DfButton>
    </template>

    <div class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5">
      <MapGraphPanel :game-key="gameKey" />
    </div>
  </DfPageShell>
</template>
