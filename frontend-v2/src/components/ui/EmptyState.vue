<script setup lang="ts">
import type { MedallionId } from '@/lib/medallions'
import MedallionIcon from './MedallionIcon.vue'

withDefaults(
  defineProps<{
    title: string
    hint?: string
    compact?: boolean
    medallion?: MedallionId | ''
  }>(),
  {
    hint: '',
    compact: false,
    medallion: 'character',
  },
)
</script>

<template>
  <div class="df-empty-state" :class="{ 'is-compact': compact }" role="status">
    <div v-if="$slots.illustration" class="df-empty-state__art" aria-hidden="true">
      <slot name="illustration" />
    </div>
    <div v-else-if="medallion" class="df-empty-state__art df-empty-state__medallion" aria-hidden="true">
      <MedallionIcon :name="medallion" :size="compact ? 44 : 64" />
    </div>
    <h3 class="df-empty-state__title">{{ title }}</h3>
    <p v-if="hint" class="df-empty-state__hint">{{ hint }}</p>
    <div v-if="$slots.actions" class="df-empty-state__actions">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped>
.df-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  gap: 10px;
  padding: 36px 24px;
  border: 1px dashed color-mix(in srgb, var(--df-accent) 34%, var(--df-border-soft));
  border-radius: var(--df-radius-lg);
  background: radial-gradient(
    ellipse 70% 60% at 50% 22%,
    color-mix(in srgb, var(--df-accent) 8%, transparent),
    color-mix(in srgb, var(--df-surface-1) 76%, transparent) 72%
  );
}

.df-empty-state.is-compact {
  padding: 20px 16px;
  gap: 6px;
}

.df-empty-state__art {
  max-width: 150px;
  opacity: 0.94;
}

.df-empty-state__medallion {
  width: 68px;
  height: 68px;
  border-radius: 50%;
  padding: 2px;
  background: radial-gradient(circle, color-mix(in srgb, var(--df-accent) 26%, transparent), transparent 72%);
  filter: drop-shadow(0 6px 16px rgba(0, 0, 0, 0.36));
}

.df-empty-state.is-compact .df-empty-state__medallion {
  width: 48px;
  height: 48px;
}

.df-empty-state__medallion img {
  width: 100%;
  height: 100%;
  border-radius: 50%;
  object-fit: cover;
  display: block;
}

.df-empty-state__title {
  margin: 0;
  font-family: var(--df-font-title);
  font-size: 16px;
  color: var(--df-accent-strong);
}

.df-empty-state__hint {
  margin: 0;
  max-width: 420px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--df-text-muted);
}

.df-empty-state__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 6px;
}
</style>
