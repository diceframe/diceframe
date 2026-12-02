<script setup lang="ts">
import { useLocale } from '@/composables/useLocale'

const props = withDefaults(defineProps<{
  steps: string[]
  current: number
  maxClickable?: number
}>(), { maxClickable: 0 })
const emit = defineEmits<{ select: [step: number] }>()
const { t } = useLocale()

function canJump(stepNum: number): boolean {
  const limit = props.maxClickable > 0 ? props.maxClickable : props.current
  return stepNum <= limit && stepNum !== props.current
}
</script>

<template>
  <ol class="ruleset-progress" :aria-label="t('createYourCharacter')">
    <li v-for="(label, index) in steps" :key="label" :class="{ active: current === index + 1, done: current > index + 1 }" :aria-current="current === index + 1 ? 'step' : undefined">
      <button
        type="button"
        class="ruleset-progress-btn"
        :disabled="!canJump(index + 1)"
        @click="canJump(index + 1) && emit('select', index + 1)"
      >
        <span>{{ current > index + 1 ? '✓' : index + 1 }}</span><b>{{ label }}</b>
      </button>
    </li>
  </ol>
</template>

<style scoped>
.ruleset-progress { display: flex; gap: 8px; padding: 0; margin: 0; list-style: none; overflow-x: auto; }
.ruleset-progress li { display: flex; align-items: center; gap: 7px; min-width: max-content; color: var(--df-text-muted); }
.ruleset-progress li::after { content: ''; width: 28px; height: 1px; background: var(--df-border-soft); }
.ruleset-progress li:last-child::after { display: none; }
.ruleset-progress-btn { display: inline-flex; align-items: center; gap: 7px; border: 0; background: transparent; color: inherit; padding: 2px 4px; cursor: pointer; font: inherit; }
.ruleset-progress-btn:disabled { cursor: default; opacity: 1; }
.ruleset-progress span { display: grid; place-items: center; width: 26px; height: 26px; border: 1px solid var(--df-border); border-radius: 50%; }
.ruleset-progress .active { color: var(--df-accent-strong); }
.ruleset-progress .active span, .ruleset-progress .done span { border-color: var(--df-accent); background: color-mix(in srgb, var(--df-accent) 18%, var(--df-surface-2)); color: var(--df-accent-strong); }
</style>
