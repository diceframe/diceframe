<script setup lang="ts">
import { ArrowLeft, PlugZap, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  gameKey: string
  loadError: string
  showEyebrow: boolean
  subtitle?: string
  repairLabel?: string
}>()

const emit = defineEmits<{ back: []; retry: []; repair: [] }>()
const { t } = useAppLocale()
</script>

<template>
  <div class="relative z-10 flex-1 grid place-items-center p-6">
    <div class="df-hero-frame df-liquid-glass max-w-md w-full rounded-3xl p-8 text-center space-y-4">
      <p v-if="showEyebrow" class="df-eyebrow">ADVENTURE TABLE</p>
      <h2 class="df-display text-xl font-bold text-[var(--text-primary)]">{{ loadError || t('chooseSavePrompt') }}</h2>
      <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ subtitle || t('overviewSubtitle') }}</p>
      <div class="flex flex-wrap items-center justify-center gap-2.5 pt-2">
        <DfButton v-if="repairLabel" data-testid="play-peer-repair-btn" variant="primary" size="md" @click="emit('repair')">
          <PlugZap class="h-4 w-4" />
          <span>{{ repairLabel }}</span>
        </DfButton>
        <DfButton :variant="repairLabel ? 'outline' : 'primary'" size="md" @click="emit('back')">
          <ArrowLeft class="h-4 w-4" />
          <span>{{ t('backToOverview') }}</span>
        </DfButton>
        <DfButton v-if="gameKey && !repairLabel" variant="outline" size="md" @click="emit('retry')">
          <RefreshCw class="h-4 w-4" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
