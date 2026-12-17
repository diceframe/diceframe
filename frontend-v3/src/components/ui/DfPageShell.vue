<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  eyebrow?: string
  title?: string
  subtitle?: string
  narrow?: boolean
  hideHeader?: boolean
}>(), {
  narrow: false,
  hideHeader: false,
})

const { locale } = useAppLocale()
// Decorative English eyebrows only enhance CJK typography; hide in Western locales to avoid duplication.
const showEyebrow = computed(() => Boolean(props.eyebrow) && (locale.value === 'zh-CN' || locale.value === 'ja'))
</script>

<template>
  <div
    class="mx-auto w-full px-6 md:px-10 py-7 space-y-6"
    :class="narrow ? 'max-w-[1200px]' : 'max-w-[1520px]'"
  >
    <header
      v-if="!hideHeader && (title || $slots.title || $slots.actions)"
      class="space-y-4"
    >
      <div class="flex flex-wrap items-end justify-between gap-4">
        <div class="flex items-start gap-3.5 min-w-0">
          <slot name="leading" />
          <div class="min-w-0">
            <p v-if="showEyebrow" class="df-eyebrow">{{ eyebrow }}</p>
            <slot name="title">
              <h1 class="df-display df-illuminated-text text-[28px] md:text-[32px] font-bold leading-tight mt-0.5 truncate">
                {{ title }}
              </h1>
            </slot>
            <p v-if="subtitle" class="text-[14px] text-[var(--text-muted)] mt-1">
              {{ subtitle }}
            </p>
          </div>
        </div>

        <div v-if="$slots.actions" class="flex flex-wrap items-center gap-2.5 shrink-0">
          <slot name="actions" />
        </div>
      </div>
      <div class="df-ornate-divider" />
    </header>

    <slot />
  </div>
</template>
