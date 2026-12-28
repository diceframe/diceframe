<script setup lang="ts">
import { ArrowLeft, ExternalLink } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  worldName?: string
  desktopDeepLink?: string
  isExternalShareGuest: boolean
}>()

const emit = defineEmits<{
  back: []
}>()

const { locale, t, options: localeOptions } = useAppLocale()
</script>

<template>
  <header class="df-on-media relative z-10 h-14 px-5 border-b border-white/10 bg-black/45 backdrop-blur-md flex items-center justify-between gap-3">
    <div class="flex items-center gap-3 min-w-0">
      <BrandLogo :size="28" />
      <span v-if="worldName" class="text-xs text-slate-300 truncate hidden sm:inline">· {{ worldName }}</span>
    </div>
    <div class="flex items-center gap-2">
      <a
        v-if="desktopDeepLink"
        data-testid="join-open-in-desktop"
        :href="desktopDeepLink"
        :aria-label="t('joinOpenInDesktopApp')"
        :title="t('joinOpenInDesktopApp')"
        class="inline-flex items-center gap-1.5 h-8 rounded-lg border border-white/15 bg-black/45 px-2.5 text-xs text-slate-200 hover:text-white hover:border-white/30 transition-colors"
      >
        <ExternalLink class="h-3.5 w-3.5" />
        <span class="hidden sm:inline">{{ t('joinOpenInDesktopApp') }}</span>
      </a>
      <select v-model="locale" class="h-8 rounded-lg border border-white/15 bg-black/45 px-2.5 py-0 leading-8 text-xs text-slate-200 outline-none">
        <option v-for="opt in localeOptions" :key="opt.value" :value="opt.value" class="bg-[var(--join-select-bg)] text-slate-100">{{ opt.short }}</option>
      </select>
      <DfButton v-if="!isExternalShareGuest" size="xs" variant="outline" class="bg-black/45 text-slate-200 border-white/15" @click="emit('back')">
        <ArrowLeft class="h-3.5 w-3.5" /><span>{{ t('backToOverview') }}</span>
      </DfButton>
    </div>
  </header>
</template>
