<script setup lang="ts">
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  total: number
  expanded: boolean
}>()

const emit = defineEmits<{
  toggle: []
}>()

const { t } = useAppLocale()
</script>

<template>
  <button
    type="button"
    data-testid="list-expand-toggle"
    class="w-full py-1 text-center text-[11px] font-medium text-[var(--accent-strong)] hover:underline cursor-pointer"
    @click="emit('toggle')"
  >
    {{ expanded ? t('collapseItems') : t('showAllItems', { count: total }) }}
  </button>
</template>
