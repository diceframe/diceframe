<script setup lang="ts">
import { ref } from 'vue'
import { Check } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { markLocaleChosen, i18n, useAppLocale, type AppLocale } from '@/lib/i18n'

const emit = defineEmits<{ confirmed: [] }>()
const { locale, t, options } = useAppLocale()
const selected = ref<AppLocale>(locale.value)

function select(next: AppLocale) {
  selected.value = next
  i18n.global.locale.value = next
}

function confirm() {
  locale.value = selected.value
  markLocaleChosen()
  emit('confirmed')
}
</script>

<template>
  <main class="relative min-h-dvh w-full overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)] flex items-center justify-center px-4 py-8">
    <div class="pointer-events-none absolute -top-28 left-1/2 h-80 w-80 -translate-x-1/2 rounded-full bg-[var(--ambient-orb-1)] blur-3xl" />
    <section class="relative z-10 w-full max-w-xl df-glass-panel rounded-3xl p-6 sm:p-8 space-y-6">
      <BrandLogo :size="36" />
      <header class="space-y-2">
        <h1 class="df-display text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
          {{ t('firstLaunchLanguageTitle') }}
        </h1>
        <p class="text-sm leading-relaxed text-[var(--text-muted)]">
          {{ t('firstLaunchLanguageDesc') }}
        </p>
      </header>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5" role="radiogroup" :aria-label="t('language')">
        <button
          v-for="opt in options"
          :key="opt.value"
          type="button"
          role="radio"
          :aria-checked="selected === opt.value"
          class="h-12 rounded-xl border px-4 inline-flex items-center justify-between gap-3 text-sm font-medium text-left transition-colors cursor-pointer"
          :class="selected === opt.value
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]'"
          @click="select(opt.value)"
        >
          <span>{{ opt.label }}</span>
          <Check v-if="selected === opt.value" class="h-4 w-4 shrink-0" />
        </button>
      </div>
      <DfButton variant="primary" size="lg" class="w-full" data-testid="first-launch-language-confirm" @click="confirm">
        {{ t('firstLaunchLanguageConfirm') }}
      </DfButton>
    </section>
  </main>
</template>
