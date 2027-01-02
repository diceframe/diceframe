<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  chapterKey?: string
  chapterName?: string
  nodeName?: string
}>(), {
  chapterKey: '',
  chapterName: '',
  nodeName: '',
})

const { t } = useAppLocale()
const visible = ref(false)
let lastSeenKey = ''
let hideTimer: ReturnType<typeof setTimeout> | null = null

function clearHideTimer() {
  if (hideTimer !== null) {
    clearTimeout(hideTimer)
    hideTimer = null
  }
}

watch(
  () => [props.chapterKey, props.chapterName] as const,
  ([key, name]) => {
    const normalizedKey = String(key || name || '').trim()
    if (!normalizedKey) return
    if (!lastSeenKey) {
      lastSeenKey = normalizedKey
      return
    }
    if (normalizedKey === lastSeenKey) return
    lastSeenKey = normalizedKey
    visible.value = true
    clearHideTimer()
    hideTimer = setTimeout(() => {
      visible.value = false
      hideTimer = null
    }, 1800)
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  clearHideTimer()
})
</script>

<template>
  <transition name="gal-curtain-fade">
    <div
      v-if="visible"
      class="absolute inset-0 flex items-center justify-center bg-[var(--overlay-scrim-deep)]/85 px-6 pointer-events-none"
      data-testid="gal-chapter-curtain"
      aria-live="polite"
    >
      <div class="text-center space-y-2 max-w-lg">
        <p class="text-[11px] font-bold uppercase tracking-[0.22em] text-[var(--accent-strong)]">
          {{ t('galChapterCurtainPrefix') }}
        </p>
        <h2 class="df-display text-2xl sm:text-3xl font-bold text-[var(--text-primary)]">
          {{ chapterName || nodeName }}
        </h2>
        <p v-if="chapterName && nodeName" class="text-sm text-[var(--text-secondary)]">
          {{ nodeName }}
        </p>
      </div>
    </div>
  </transition>
</template>

<style scoped>
.gal-curtain-fade-enter-active,
.gal-curtain-fade-leave-active {
  transition: opacity 0.45s ease;
}
.gal-curtain-fade-enter-from,
.gal-curtain-fade-leave-to {
  opacity: 0;
}
</style>
