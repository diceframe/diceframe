<script setup lang="ts">
import type { Component } from 'vue'
import type { MedallionId } from '@/lib/medallions'

export interface ActionHandItem {
  text: string
  icon?: Component
  medallion?: MedallionId
}

defineProps<{
  items: ActionHandItem[]
  generated?: boolean
  disabled?: boolean
  label?: string
}>()

const emit = defineEmits<{
  select: [text: string]
}>()
</script>

<template>
  <div
    class="quick-actions df-action-hand"
    :class="{ 'is-generated': generated }"
    :aria-label="label"
    data-testid="action-hand-fan"
  >
    <button
      v-for="(action, index) in items"
      :key="`${index}-${action.text}`"
      type="button"
      class="df-hand-card"
      data-df-ui="button"
      :disabled="disabled"
      @click="emit('select', action.text)"
    >
      <span class="df-hand-card__icon" :class="{ 'is-cue': generated }" aria-hidden="true">
        <component v-if="action.icon" :is="action.icon" :size="14" :stroke-width="1.8" aria-hidden="true" />
      </span>
      <span class="quick-action-label df-hand-card__label">{{ action.text }}</span>
    </button>
  </div>
</template>

<style scoped>
.df-action-hand {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 10px;
  padding: 2px 0;
  overflow: visible;
  max-height: none;
}

.df-action-hand.is-generated {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.df-hand-card {
  position: relative;
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  min-width: 0;
  min-height: 44px;
  padding: 8px 12px 8px 10px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 26%, var(--df-border-soft));
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-surface-2) 92%, var(--df-surface-1)),
    color-mix(in srgb, var(--df-surface-1) 96%, var(--df-canvas))
  );
  color: var(--df-text);
  font-size: 13px;
  line-height: 1.38;
  text-align: left;
  white-space: normal;
  cursor: pointer;
  box-shadow:
    inset 0 1px 0 rgba(255, 244, 212, 0.08),
    0 2px 8px rgba(0, 0, 0, 0.16);
  transition:
    transform 0.16s cubic-bezier(0.22, 1, 0.36, 1),
    border-color 0.16s ease,
    background 0.16s ease,
    box-shadow 0.18s ease;
}

.df-action-hand:not(.is-generated) .df-hand-card {
  justify-content: flex-start;
  padding: 8px 10px;
  font-size: 13px;
}

.df-hand-card__icon {
  flex: none;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 1px solid color-mix(in srgb, var(--df-accent) 36%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-accent) 10%, var(--df-surface-1));
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--df-accent-strong);
  transition: transform 0.16s ease, border-color 0.16s ease, background 0.16s ease;
}

.df-hand-card__icon.is-cue {
  width: 22px;
  height: 22px;
  border-color: color-mix(in srgb, var(--df-accent) 28%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-accent) 8%, transparent);
  color: var(--df-accent);
}

.df-hand-card__label {
  min-width: 0;
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.df-hand-card:hover:not(:disabled),
.df-hand-card:focus-visible:not(:disabled) {
  border-color: color-mix(in srgb, var(--df-accent-strong) 72%, var(--df-border-soft));
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-accent) 12%, var(--df-surface-2)),
    color-mix(in srgb, var(--df-surface-1) 96%, var(--df-canvas))
  );
  transform: translateY(-1px);
  box-shadow:
    inset 0 1px 0 rgba(255, 248, 224, 0.18),
    0 6px 16px rgba(0, 0, 0, 0.24),
    0 0 0 1px color-mix(in srgb, var(--df-accent) 26%, transparent);
}

.df-hand-card:hover:not(:disabled) .df-hand-card__icon.is-cue {
  transform: translateX(2px);
  border-color: var(--df-accent-strong);
  color: var(--df-accent-strong);
}

.df-hand-card:focus-visible {
  outline: 2px solid var(--df-interactive);
  outline-offset: 2px;
}

.df-hand-card:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  transform: none;
}

@container action-composer (max-width: 580px) {
  .df-action-hand:not(.is-generated) {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px;
  }
}

@container action-composer (max-width: 520px) {
  .df-action-hand.is-generated {
    grid-template-columns: minmax(0, 1fr);
    gap: 6px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .df-hand-card,
  .df-hand-card:hover:not(:disabled),
  .df-hand-card:hover:not(:disabled) .df-hand-card__icon.is-cue {
    transform: none;
  }
}
</style>
