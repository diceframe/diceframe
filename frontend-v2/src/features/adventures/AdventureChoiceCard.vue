<script setup lang="ts">
import { computed } from 'vue'
import { useLocale } from '@/composables/useLocale'
import { choiceCopy } from './choiceCopy'
import { choiceCardCopy } from './choiceCardCopy'
import type { ChoiceTransition, PendingChoice } from './pendingChoice'

const props = defineProps<{ choice: PendingChoice; isGm: boolean; busy: boolean; error?: string }>()
const emit = defineEmits<{ choose: [choiceId: string]; openPanel: [] }>()
const { locale } = useLocale()
const copy = computed(() => choiceCardCopy(locale.value))
const action = computed(() => choiceCopy(locale.value)[props.isGm ? 'confirm' : 'request'])
const body = computed(() => copy.value.body
  .replace('{node}', props.choice.node.name || props.choice.node.id)
  .replace('{reason}', props.choice.reason))
const options = computed(() => (props.choice.node.transitions || []).filter(
  (transition): transition is ChoiceTransition & { choice_id: string } => Boolean(transition.choice_id),
))
</script>

<template>
  <section class="adventure-choice-card" data-testid="adventure-choice-card" aria-live="polite">
    <div class="adventure-choice-card-copy">
      <strong>{{ copy.title }}</strong>
      <span>{{ body }}</span>
    </div>
    <div class="adventure-choice-card-options">
      <button v-for="option in options" :key="option.choice_id" class="adventure-choice-card-option" type="button"
        :data-testid="`adventure-choice-card-${choice.node.id}-${option.choice_id}`" :disabled="busy"
        @click="emit('choose', option.choice_id)">{{ action }}: {{ option.choice_label || option.choice_id }}</button>
      <button class="adventure-choice-card-open" type="button" data-testid="adventure-choice-card-open" :disabled="busy"
        @click="emit('openPanel')">{{ copy.open }}</button>
    </div>
    <p v-if="error" class="adventure-choice-card-error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.adventure-choice-card { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin: 0 0 12px; padding: 12px 14px; border: 1px solid color-mix(in srgb, var(--df-accent-strong, var(--df-interactive)) 55%, var(--df-border-soft)); border-left: 3px solid var(--df-accent-strong, var(--df-interactive)); border-radius: var(--df-radius-md); background: color-mix(in srgb, var(--df-interactive) 9%, var(--df-surface)); }
.adventure-choice-card-copy { display: grid; gap: 5px; min-width: 0; }
.adventure-choice-card-copy strong { color: var(--df-text); font-size: 14px; }
.adventure-choice-card-copy span { color: var(--df-text-secondary); font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
.adventure-choice-card-options { display: flex; flex: 0 0 auto; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.adventure-choice-card-option, .adventure-choice-card-open { min-height: 38px; padding: 7px 11px; border-radius: var(--df-radius-sm); white-space: normal; overflow-wrap: anywhere; max-width: 100%; }
.adventure-choice-card-option { border: 1px solid var(--df-border); color: var(--df-text); background: var(--df-control-bg); font-weight: 650; }
.adventure-choice-card-open { border: 0; color: var(--df-interactive-strong, var(--df-interactive)); background: transparent; font-size: 12px; }
.adventure-choice-card-option:hover:not(:disabled), .adventure-choice-card-open:hover:not(:disabled) { border-color: var(--df-interactive); }
.adventure-choice-card-option:disabled, .adventure-choice-card-open:disabled { opacity: .6; cursor: default; }
.adventure-choice-card-error { flex-basis: 100%; margin: 0; color: var(--df-danger); font-size: 12px; }
.adventure-choice-card:has(.adventure-choice-card-error) { flex-wrap: wrap; }
@media (max-width: 680px) {
  .adventure-choice-card { align-items: stretch; flex-direction: column; }
  .adventure-choice-card-options { justify-content: flex-start; }
  .adventure-choice-card-option { flex: 1 1 180px; }
}
</style>
