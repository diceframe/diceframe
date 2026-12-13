<script setup lang="ts">
export interface DiamondStepItem {
  id: string
  label: string
  disabled?: boolean
}

const props = withDefaults(defineProps<{
  steps: readonly DiamondStepItem[]
  activeIndex: number
  clickable?: boolean
}>(), {
  clickable: false,
})

const emit = defineEmits<{ select: [index: number] }>()

function onSelect(index: number, item: DiamondStepItem) {
  if (!props.clickable || item.disabled) return
  emit('select', index)
}
</script>

<template>
  <ol class="df-diamond-stepper" role="list">
    <li
      v-for="(item, index) in props.steps"
      :key="item.id"
      class="df-diamond-stepper__item"
      :class="{
        'is-done': index < props.activeIndex,
        'is-active': index === props.activeIndex,
      }"
    >
      <span v-if="index > 0" class="df-diamond-stepper__line" aria-hidden="true" />
      <button
        type="button"
        class="df-diamond-stepper__btn"
        data-df-ui="button"
        :disabled="!props.clickable || item.disabled"
        :aria-current="index === props.activeIndex ? 'step' : undefined"
        @click="onSelect(index, item)"
      >
        <span class="df-diamond-stepper__gem" aria-hidden="true" />
        <span class="df-diamond-stepper__label">{{ item.label }}</span>
      </button>
    </li>
  </ol>
</template>

<style scoped>
.df-diamond-stepper {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  margin: 0;
  padding: 6px 4px;
  list-style: none;
}

.df-diamond-stepper__item {
  position: relative;
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: center;
}

.df-diamond-stepper__line {
  position: absolute;
  top: 9px;
  left: -50%;
  right: 50%;
  height: 1px;
  background: var(--df-border-soft);
  transition: background-color var(--df-dur-move) ease;
}

.df-diamond-stepper__item.is-done .df-diamond-stepper__line,
.df-diamond-stepper__item.is-active .df-diamond-stepper__line {
  background: var(--df-accent);
}

.df-diamond-stepper__btn {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 7px;
  padding: 2px 6px;
  border: none;
  background: transparent;
  color: var(--df-text-muted);
  cursor: pointer;
}
.df-diamond-stepper__btn:disabled {
  cursor: default;
}

.df-diamond-stepper__gem {
  width: 11px;
  height: 11px;
  transform: rotate(45deg);
  border: 1.5px solid var(--df-border);
  background: var(--df-canvas);
  transition:
    transform var(--df-dur-move) var(--df-ease-spring),
    background-color var(--df-dur-quick) ease,
    border-color var(--df-dur-quick) ease,
    box-shadow var(--df-dur-move) ease;
}

.df-diamond-stepper__item.is-done .df-diamond-stepper__gem {
  background: var(--df-accent);
  border-color: var(--df-accent-strong);
}

.df-diamond-stepper__item.is-active .df-diamond-stepper__gem {
  background: var(--df-accent-strong);
  border-color: #fff6de;
  transform: rotate(45deg) scale(1.26);
  box-shadow: 0 0 12px color-mix(in srgb, var(--df-accent) 70%, transparent);
}

.df-diamond-stepper__label {
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
}

.df-diamond-stepper__item.is-done .df-diamond-stepper__label {
  color: var(--df-text-secondary);
}

.df-diamond-stepper__item.is-active .df-diamond-stepper__label {
  color: var(--df-accent-strong);
  font-weight: 700;
}
</style>
