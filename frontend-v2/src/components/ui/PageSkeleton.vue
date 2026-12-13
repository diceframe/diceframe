<script setup lang="ts">
const props = withDefaults(defineProps<{
  variant?: 'cards' | 'list' | 'split'
  count?: number
}>(), {
  variant: 'cards',
  count: 4,
})
</script>

<template>
  <div class="df-page-skeleton" :class="`is-${props.variant}`" aria-busy="true" aria-live="polite">
    <template v-if="props.variant === 'cards'">
      <div v-for="i in props.count" :key="i" class="df-page-skeleton__card">
        <div class="df-page-skeleton__row">
          <span class="df-skeleton-line df-page-skeleton__avatar" />
          <div class="df-page-skeleton__stack">
            <span class="df-skeleton-line" style="height: 13px; width: 58%;" />
            <span class="df-skeleton-line" style="height: 10px; width: 38%;" />
          </div>
        </div>
        <span class="df-skeleton-line" style="height: 64px; width: 100%;" />
        <div class="df-page-skeleton__row">
          <span class="df-skeleton-line" style="height: 22px; width: 32%;" />
          <span class="df-skeleton-line" style="height: 22px; width: 26%;" />
        </div>
      </div>
    </template>

    <template v-else-if="props.variant === 'split'">
      <div class="df-page-skeleton__side">
        <span class="df-skeleton-line" style="height: 18px; width: 48%;" />
        <span class="df-skeleton-line" style="height: 92px; width: 100%;" />
        <span class="df-skeleton-line" style="height: 68px; width: 100%;" />
      </div>
      <div class="df-page-skeleton__main">
        <span class="df-skeleton-line" style="height: 22px; width: 42%;" />
        <span class="df-skeleton-line" style="height: 140px; width: 100%;" />
        <span class="df-skeleton-line" style="height: 84px; width: 100%;" />
      </div>
    </template>

    <template v-else>
      <div v-for="i in props.count" :key="i" class="df-page-skeleton__list-row">
        <span class="df-skeleton-line df-page-skeleton__avatar" />
        <div class="df-page-skeleton__stack">
          <span class="df-skeleton-line" style="height: 13px; width: 45%;" />
          <span class="df-skeleton-line" style="height: 10px; width: 72%;" />
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.df-page-skeleton.is-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 14px;
}

.df-page-skeleton.is-split {
  display: grid;
  grid-template-columns: minmax(220px, 280px) minmax(0, 1fr);
  gap: 16px;
}

.df-page-skeleton.is-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.df-page-skeleton__card,
.df-page-skeleton__side,
.df-page-skeleton__main,
.df-page-skeleton__list-row {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  border-radius: var(--df-radius-md);
  border: 1px solid var(--df-border-soft);
  background: color-mix(in srgb, var(--df-surface-1) 86%, transparent);
}

.df-page-skeleton__list-row {
  flex-direction: row;
  align-items: center;
}

.df-page-skeleton__row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.df-page-skeleton__stack {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 7px;
}

.df-page-skeleton__avatar {
  flex: none;
  width: 36px;
  height: 36px;
  border-radius: 999px;
}

@media (max-width: 720px) {
  .df-page-skeleton.is-split {
    grid-template-columns: 1fr;
  }
}
</style>
