<script setup lang="ts">
import { ArrowLeft, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  gameKey: string
  loadError: string
  showEyebrow: boolean
}>()

const emit = defineEmits<{ back: []; retry: [] }>()
const { t } = useAppLocale()
</script>

<template>
  <div class="relative z-10 flex-1 grid place-items-center p-6">
    <div class="df-hero-frame df-liquid-glass max-w-md w-full rounded-3xl p-8 text-center space-y-4">
      <p v-if="showEyebrow" class="df-eyebrow">ADVENTURE TABLE</p>
      <h2 class="df-display text-xl font-bold text-[var(--text-primary)]">{{ loadError || t('chooseSavePrompt') }}</h2>
      <p class="text-xs text-[var(--text-muted)]">{{ t('overviewSubtitle') }}</p>
      <div class="flex items-center justify-center gap-2.5 pt-2">
        <DfButton variant="primary" size="md" @click="emit('back')">
          <ArrowLeft class="h-4 w-4" />
          <span>{{ t('backToOverview') }}</span>
        </DfButton>
        <DfButton v-if="gameKey" variant="outline" size="md" @click="emit('retry')">
          <RefreshCw class="h-4 w-4" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
