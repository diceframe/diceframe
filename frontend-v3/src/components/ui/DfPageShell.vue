<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  eyebrow?: string
  title?: string
  subtitle?: string
  narrow?: boolean
  hideHeader?: boolean
  /** Compact padding and vertical rhythm for dense workbench pages. */
  dense?: boolean
  /** Drop max-width and horizontal padding for full-width canvas/map-like pages. */
  fullBleed?: boolean
}>(), {
  narrow: false,
  hideHeader: false,
  dense: false,
  fullBleed: false,
})

const { locale } = useAppLocale()
// Decorative English eyebrows only enhance CJK typography; hide in Western locales to avoid duplication.
const showEyebrow = computed(() => Boolean(props.eyebrow) && (locale.value === 'zh-CN' || locale.value === 'ja'))

const rootClass = computed(() => {
  if (props.fullBleed) {
    return props.dense ? 'w-full py-4 space-y-3' : 'w-full py-7 space-y-6'
  }
  return [
    'mx-auto w-full',
    props.dense ? 'px-3 sm:px-4 md:px-6 py-3 sm:py-4 space-y-3' : 'px-4 sm:px-6 md:px-10 py-5 sm:py-7 space-y-5 sm:space-y-6',
    props.narrow ? 'max-w-[1200px]' : 'max-w-[1520px]',
  ]
})
</script>

<template>
  <div :class="rootClass">
    <header
      v-if="!hideHeader && (title || $slots.title || $slots.actions)"
      :class="[
        fullBleed ? 'px-4 sm:px-6 md:px-10' : null,
        dense ? 'space-y-2.5' : 'space-y-4',
      ]"
    >
      <div class="flex flex-wrap items-end justify-between" :class="dense ? 'gap-3' : 'gap-4'">
        <div class="flex items-start gap-3.5 min-w-0">
          <slot name="leading" />
          <div class="min-w-0">
            <p v-if="showEyebrow" class="df-eyebrow">{{ eyebrow }}</p>
            <slot name="title">
              <h1 class="df-display df-illuminated-text text-[22px] sm:text-[28px] md:text-[32px] font-bold leading-tight mt-0.5 break-words sm:truncate">
                {{ title }}
              </h1>
            </slot>
            <p v-if="subtitle" class="text-[14px] text-[var(--text-muted)] mt-1">
              {{ subtitle }}
            </p>
          </div>
        </div>

        <div v-if="$slots.actions" class="flex flex-wrap items-center gap-2.5 shrink-0 max-w-full">
          <slot name="actions" />
        </div>
      </div>
      <div class="df-ornate-divider" />
    </header>

    <slot />
  </div>
</template>
