<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { NIcon } from 'naive-ui'
import { ChevronDownOutline, InformationCircleOutline } from '@vicons/ionicons5'
import { useLocale } from '@/composables/useLocale'
import { pageGuideCopy, type PageGuideId } from '@/features/onboarding/pageGuideCopy'

const props = defineProps<{ guideId: PageGuideId; dense?: boolean }>()

const { locale } = useLocale()
const copy = computed(() => pageGuideCopy(locale.value))
const guide = computed(() => copy.value.pages[props.guideId])
const panelId = `page-guide-${useId()}`

// One flag per page: the guide starts collapsed, and a reader who opens a
// workspace's hints keeps them open on later visits.
const storageKey = `diceframe:page-guide:v1:${props.guideId}`

function readOpen(): boolean {
  try {
    return localStorage.getItem(storageKey) === '1'
  } catch {
    // Storage can be blocked by browser policy; the guide still works per visit.
    return false
  }
}

const open = ref(readOpen())

function toggle(): void {
  open.value = !open.value
  try {
    localStorage.setItem(storageKey, open.value ? '1' : '0')
  } catch {
    // A failed write should never block toggling for this visit.
  }
}
</script>

<template>
  <section class="page-guide" :class="{ 'is-collapsed': !open, 'is-dense': dense }" :aria-label="copy.label" :data-guide-id="guideId" data-testid="page-guide">
    <button
      type="button"
      class="page-guide-toggle"
      :aria-expanded="open"
      :aria-controls="panelId"
      :title="copy.label"
      data-testid="page-guide-toggle"
      @click="toggle"
    >
      <NIcon :component="InformationCircleOutline" class="page-guide-icon" aria-hidden="true" />
      <span class="page-guide-label">{{ copy.label }}</span>
      <NIcon :component="ChevronDownOutline" class="page-guide-chevron" :class="{ open }" aria-hidden="true" />
    </button>
    <ul v-show="open" :id="panelId" class="page-guide-items" data-testid="page-guide-items">
      <li v-for="item in guide" :key="item.title">
        <strong>{{ item.title }}</strong>
        <span>{{ item.text }}</span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.page-guide {
  display: grid;
  gap: 6px;
  padding: 8px 14px 12px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 26%, var(--df-border-soft));
  border-radius: var(--df-radius-md, 10px);
  background: color-mix(in srgb, var(--df-accent) 5%, var(--df-surface-1));
}
.page-guide.is-collapsed { padding-bottom: 8px; }
.page-guide-toggle {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  justify-self: start;
  gap: 7px;
  padding: 0 4px;
  border: 0;
  border-radius: var(--df-radius-sm, 6px);
  color: var(--df-text-secondary);
  background: transparent;
  font: 650 12px/1.3 var(--df-font-body);
  letter-spacing: .02em;
  cursor: pointer;
}
.page-guide-toggle:hover { color: var(--df-text); }
.page-guide-toggle:focus-visible { outline: 2px solid var(--df-interactive-strong); outline-offset: 2px; }
.page-guide-icon { color: var(--df-accent-strong); font-size: 15px; }
.page-guide-chevron { font-size: 13px; transition: transform 150ms ease; }
.page-guide-chevron.open { transform: rotate(180deg); }
.page-guide-items {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px 22px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.page-guide.is-dense { text-align: left; }
.page-guide.is-dense .page-guide-items { grid-template-columns: minmax(0, 1fr); }
.page-guide-items li {
  display: grid;
  gap: 2px;
  min-width: 0;
  padding-left: 10px;
  border-left: 2px solid color-mix(in srgb, var(--df-accent) 42%, transparent);
}
.page-guide-items strong { color: var(--df-text); font-size: 12.5px; font-weight: 650; }
.page-guide-items span { color: var(--df-text-muted); font-size: 12px; line-height: 1.5; }
@media (max-width: 900px) {
  .page-guide-items { grid-template-columns: 1fr; gap: 8px; }
}
@media (prefers-reduced-motion: reduce) {
  .page-guide-chevron { transition: none; }
}
</style>
