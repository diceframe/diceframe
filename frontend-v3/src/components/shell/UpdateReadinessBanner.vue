<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { Loader2 } from 'lucide-vue-next'
import { systemApi } from '@/api/endpoints'
import { useAppLocale } from '@/lib/i18n'

const { t } = useAppLocale()
const pending = ref(false)
let active = true
let timer: ReturnType<typeof setTimeout> | undefined

async function check() {
  try {
    const result = await systemApi.updateHealth()
    if (!active) return
    pending.value = Boolean(result?.update_pending)
  } catch {
    if (!active) return
  }
  if (pending.value && active) {
    timer = setTimeout(() => { void check() }, 2000)
  }
}

onMounted(() => { void check() })
onBeforeUnmount(() => {
  active = false
  if (timer !== undefined) clearTimeout(timer)
})
</script>

<template>
  <div
    v-if="pending"
    role="status"
    aria-live="polite"
    class="fixed left-1/2 -translate-x-1/2 bottom-20 z-[var(--z-banner)] max-w-[calc(100vw-2rem)] rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/95 backdrop-blur-md px-4 py-2.5 shadow-xl text-xs font-medium text-[var(--text-primary)] inline-flex items-center gap-2.5 pointer-events-none"
  >
    <Loader2 class="h-4 w-4 animate-spin text-[var(--accent-strong)] shrink-0" />
    <span>{{ t('updateDataValidating') }}</span>
  </div>
</template>
