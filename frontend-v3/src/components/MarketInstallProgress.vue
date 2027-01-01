<script setup lang="ts">
import { computed } from 'vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { transfers } from '@/composables/marketTransfer'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ transferKey: string; label: string }>()
const { t, locale } = useAppLocale()
const state = computed(() => transfers.get(props.transferKey))
const percent = computed(() => {
  const value = state.value
  if (value?.stage === 'downloading' && value.total > 0) return Math.floor(value.done * 100 / value.total)
  return undefined
})

function size(bytes: number) {
  const large = bytes >= 1000000
  const small = bytes < 1000
  return new Intl.NumberFormat(locale.value, {
    style: 'unit', unit: large ? 'megabyte' : small ? 'byte' : 'kilobyte', maximumFractionDigits: 1,
  }).format(bytes / (large ? 1000000 : small ? 1 : 1000))
}

const caption = computed(() => {
  const value = state.value
  if (value?.stage === 'preparing') return t('preparing')
  if (value?.stage !== 'downloading') return props.label
  const downloaded = size(value.done)
  const details = percent.value === undefined ? downloaded : `${downloaded} / ${size(value.total)} · ${percent.value}%`
  return `${t('marketDownloading')} · ${details}`
})
</script>

<template>
  <div class="w-full space-y-1">
    <span class="text-[11px] font-medium tabular-nums">{{ caption }}</span>
    <DfProgressBar :label="caption" :percent="percent" />
  </div>
</template>
