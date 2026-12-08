<script setup lang="ts">
import { computed } from 'vue'
import { useLocale } from '@/composables/useLocale'
import PageGuide from './PageGuide.vue'
import type { PageGuideId } from '@/features/onboarding/pageGuideCopy'

const props = defineProps<{
  kicker: string
  title: string
  description?: string
  headingAriaLabel?: string
  compact?: boolean
  alwaysShowKicker?: boolean
  /** Shows the collapsible "what you can do here" guide for this page. */
  guideId?: PageGuideId
}>()
const { locale } = useLocale()
// In English the kicker and title are both English and often repeat each other —
// hide the kicker to avoid redundancy unless the caller carries a distinct category/meta label.
const showKicker = computed(() => Boolean(props.alwaysShowKicker) || locale.value !== 'en')
</script>

<template>
  <header class="content-page-heading" :class="{ 'is-compact': compact }">
    <div class="content-page-heading-main">
      <div v-if="$slots.leading" class="content-page-heading-leading"><slot name="leading" /></div>
      <div class="content-page-heading-copy">
        <p v-if="showKicker && kicker" class="eyebrow content-page-heading-kicker">{{ kicker }}</p>
        <div class="content-page-heading-title-row">
          <div class="content-page-heading-title-main">
            <h1 :aria-label="headingAriaLabel">{{ title }}</h1>
            <PageGuide v-if="guideId" :guide-id="guideId" />
          </div>
          <slot name="title-actions" />
        </div>
        <p v-if="description && !compact" class="view-intro">{{ description }}</p>
        <p v-else-if="description" class="view-intro view-intro-compact">{{ description }}</p>
        <slot name="meta" />
      </div>
    </div>
    <div v-if="$slots.actions" class="content-page-heading-actions"><slot name="actions" /></div>
  </header>
</template>

<style scoped>
.content-page-heading { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 20px; min-width: 0; margin: 0 0 18px; padding: 10px 0 14px; border-bottom: 1px solid var(--df-border-soft); }
.content-page-heading-guide { flex: 1 0 100%; min-width: 0; }
.content-page-heading.is-compact { margin: 0 0 14px; padding: 6px 0 12px; }
.content-page-heading-main { display: flex; align-items: flex-start; gap: 12px; min-width: 0; flex: 1 1 auto; }
.content-page-heading-leading { flex: none; display: inline-flex; align-items: center; padding-top: 2px; }
.content-page-heading-copy { min-width: 0; max-width: 760px; }
.content-page-heading-kicker { margin: 0 0 5px; color: var(--df-interactive-strong); font-size: 10px; font-weight: 700; letter-spacing: .16em; text-transform: uppercase; line-height: 1.2; }
.content-page-heading-title-row { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
.content-page-heading-title-main { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 10px; min-width: 0; }
.content-page-heading h1 { margin: 0; font: 700 clamp(26px, 2.8vw, 38px)/1.18 var(--df-font-title); letter-spacing: -.02em; }
.content-page-heading.is-compact h1 { font-size: clamp(20px, 1.9vw, 26px); line-height: 1.22; }
.content-page-heading .view-intro { margin: 6px 0 0; max-width: 68ch; color: var(--df-text-muted); font-size: 14px; line-height: 1.55; }
.content-page-heading .view-intro-compact { font-size: 13px; margin-top: 4px; }
.content-page-heading-actions { flex: 0 1 auto; min-width: 0; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
@media (max-width: 760px) { .content-page-heading { align-items: stretch; flex-direction: column; gap: 12px; padding-top: 6px; } .content-page-heading-actions { width: 100%; } .content-page-heading-guide { flex: 0 0 auto; width: 100%; } }
</style>
