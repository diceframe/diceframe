<script setup lang="ts">
import type { Component } from 'vue'
import { medallionUrl, type MedallionId } from '@/lib/medallions'

export interface ActionHandItem {
  text: string
  icon?: Component
  medallion?: MedallionId
}

defineProps<{
  items: ActionHandItem[]
  generated?: boolean
  disabled?: boolean
  ariaLabel: string
}>()

const emit = defineEmits<{
  select: [text: string]
}>()

function cardTilt(index: number, total: number): string {
  if (total <= 1 || total > 6) return '0deg'
  const mid = (total - 1) / 2
  const deg = (index - mid) * 1.65
  return `${deg.toFixed(2)}deg`
}

function cardLift(index: number, total: number): string {
  if (total <= 2 || total > 6) return '0px'
  const mid = (total - 1) / 2
  const dist = Math.abs(index - mid)
  return `${(dist * dist * 1.6).toFixed(1)}px`
}
</script>

<template>
  <div
    class="quick-actions df-action-hand"
    :class="{ 'is-generated': generated, 'is-fan': items.length >= 2 && items.length <= 6 }"
    :aria-label="ariaLabel"
    data-testid="action-hand-fan"
  >
    <button
      v-for="(action, index) in items"
      :key="`${index}-${action.text}`"
      type="button"
      class="df-hand-card"
      data-df-ui="button"
      :disabled="disabled"
      :style="{ '--card-tilt': cardTilt(index, items.length), '--card-drop': cardLift(index, items.length) }"
      @click="emit('select', action.text)"
    >
      <span class="df-hand-card__icon" aria-hidden="true">
        <img
          v-if="action.medallion"
          :src="medallionUrl(action.medallion)"
          alt=""
          width="24"
          height="24"
          class="df-hand-card__medallion"
        />
        <component v-else-if="action.icon" :is="action.icon" :size="15" :stroke-width="1.6" />
      </span>
      <span class="quick-action-label df-hand-card__label">{{ action.text }}</span>
    </button>
  </div>
</template>

<style scoped>
.df-action-hand {
  display: flex;
  flex-wrap: wrap;
  align-items: stretch;
  justify-content: center;
  gap: 8px;
  padding: 6px 4px 4px;
}

.df-hand-card {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 280px;
  min-height: 40px;
  padding: 7px 12px 7px 8px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 40%, var(--df-border-soft));
  background: linear-gradient(
    170deg,
    color-mix(in srgb, var(--df-surface-3) 84%, var(--df-surface-2)),
    color-mix(in srgb, var(--df-surface-1) 96%, var(--df-canvas))
  );
  color: var(--df-text);
  font-size: 12.5px;
  line-height: 1.3;
  text-align: left;
  cursor: pointer;
  box-shadow:
    inset 0 1px 0 rgba(255, 244, 212, 0.14),
    0 4px 12px rgba(0, 0, 0, 0.24);
  transform: translateY(var(--card-drop, 0px)) rotate(var(--card-tilt, 0deg));
  transition:
    transform 0.22s cubic-bezier(0.22, 1, 0.36, 1),
    border-color 0.18s ease,
    box-shadow 0.2s ease,
    opacity 0.18s ease;
}

.df-action-hand.is-generated .df-hand-card {
  flex: 1 1 180px;
  max-width: 340px;
}

.df-hand-card__icon {
  flex: none;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--df-accent-strong);
}

.df-hand-card__medallion {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  object-fit: cover;
  display: block;
  box-shadow: 0 2px 5px rgba(0, 0, 0, 0.38);
}

.df-hand-card__label {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.df-hand-card:hover:not(:disabled),
.df-hand-card:focus-visible:not(:disabled) {
  z-index: 3;
  border-color: var(--df-accent-strong);
  transform: translateY(-6px) rotate(0deg) scale(1.03);
  box-shadow:
    inset 0 1px 0 rgba(255, 248, 224, 0.28),
    0 10px 22px rgba(0, 0, 0, 0.34),
    0 0 0 1px color-mix(in srgb, var(--df-accent) 44%, transparent);
}

/* Pure-CSS :has() neighbor parting while hovering a card in the fan */
@media (hover: hover) and (min-width: 801px) {
  .df-action-hand.is-fan:has(.df-hand-card:hover) .df-hand-card:not(:hover) {
    opacity: 0.84;
  }
  .df-action-hand.is-fan .df-hand-card:has(~ .df-hand-card:hover) {
    transform: translateX(-5px) translateY(var(--card-drop, 0px)) rotate(calc(var(--card-tilt, 0deg) - 1.5deg));
  }
  .df-action-hand.is-fan .df-hand-card:hover ~ .df-hand-card {
    transform: translateX(5px) translateY(var(--card-drop, 0px)) rotate(calc(var(--card-tilt, 0deg) + 1.5deg));
  }
}

.df-hand-card:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  transform: none;
}

@media (max-width: 800px), (prefers-reduced-motion: reduce) {
  .df-hand-card {
    transform: none;
  }
  .df-hand-card:hover:not(:disabled) {
    transform: none;
  }
}
</style>
