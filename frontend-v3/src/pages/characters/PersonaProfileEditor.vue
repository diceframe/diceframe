<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import {
  PERSONA_SLOTS,
  PERSONA_TOTAL_LIMIT,
  type PersonaProfileFields,
  type PersonaSlot,
} from './personaProfile'

const props = withDefaults(defineProps<{
  hideBackstory?: boolean
}>(), { hideBackstory: false })

const model = defineModel<PersonaProfileFields>({ required: true })
const { t } = useAppLocale()

const visibleSlots = computed(() =>
  props.hideBackstory
    ? PERSONA_SLOTS.filter(slot => slot.key !== 'backstory')
    : PERSONA_SLOTS,
)

const totalLength = computed(() =>
  visibleSlots.value.reduce((sum, slot) => sum + (model.value[slot.key] || '').length, 0),
)

function setValue(key: PersonaSlot, value: string): void {
  model.value = { ...model.value, [key]: value }
}
</script>

<template>
  <section
    data-testid="persona-profile-editor"
    class="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <span class="text-xs font-semibold text-[var(--text-primary)]">{{ t('characterPersonaTitle') }}</span>
      <span data-testid="persona-profile-total" class="font-mono text-[11px] text-[var(--text-muted)]">
        {{ t('workbenchPersona.counter', { count: totalLength, limit: PERSONA_TOTAL_LIMIT }) }}
      </span>
    </div>
    <p class="text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('characterPersonaHint') }}</p>
    <p
      v-if="totalLength > PERSONA_TOTAL_LIMIT"
      data-testid="persona-profile-total-over"
      class="text-[11px] text-[var(--accent-strong)]"
    >
      {{ t('workbenchPersona.totalOverLimit', { limit: PERSONA_TOTAL_LIMIT }) }}
    </p>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <label
        v-for="slot in visibleSlots"
        :key="slot.key"
        class="space-y-1"
        :class="slot.key === 'backstory' ? 'sm:col-span-2' : ''"
      >
        <span class="flex items-center justify-between text-[11px]">
          <span class="font-medium text-[var(--text-secondary)]">{{ t(slot.labelKey) }}</span>
          <span :data-testid="`persona-profile-counter-${slot.key}`" class="font-mono text-[var(--text-muted)]">
            {{ (model[slot.key] || '').length }} / {{ slot.limit }}
          </span>
        </span>
        <textarea
          :data-testid="`persona-profile-input-${slot.key}`"
          :rows="slot.key === 'backstory' ? 3 : 2"
          :value="model[slot.key] || ''"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-2 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)] resize-y"
          @input="setValue(slot.key, ($event.target as HTMLTextAreaElement).value)"
        />
      </label>
    </div>
  </section>
</template>
