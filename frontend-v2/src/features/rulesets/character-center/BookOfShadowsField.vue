<script setup lang="ts">
import { computed } from 'vue'
import type { RestBookOfShadows } from '@/api/types'
import { useLocale } from '@/composables/useLocale'

const props = defineProps<{
  field: RestBookOfShadows
  cantrips: string[]
  rituals: string[]
}>()

const emit = defineEmits<{
  'update:cantrips': [value: string[]]
  'update:rituals': [value: string[]]
}>()

const { t } = useLocale()

const complete = computed(() => (
  props.cantrips.length === props.field.cantrip_count
  && props.rituals.length === props.field.ritual_count
))
const partial = computed(() => (
  !complete.value && (props.cantrips.length > 0 || props.rituals.length > 0)
))

function toggle(slot: 'cantrips' | 'rituals', ref: string): void {
  const selected = slot === 'cantrips' ? props.cantrips : props.rituals
  const limit = slot === 'cantrips'
    ? props.field.cantrip_count
    : props.field.ritual_count
  const next = selected.includes(ref)
    ? selected.filter(item => item !== ref)
    : selected.length < limit ? [...selected, ref] : selected
  if (slot === 'cantrips') emit('update:cantrips', next)
  else emit('update:rituals', next)
}
</script>

<template>
  <fieldset class="rest-book-of-shadows" data-testid="book-of-shadows">
    <legend>{{ t('bookOfShadowsTitle') }}</legend>
    <p class="rest-options-help">{{ t('bookOfShadowsHint') }}</p>
    <div class="spell-pick-group">
      <h4>{{ t('bookOfShadowsCantrips', { chosen: cantrips.length, total: field.cantrip_count }) }}</h4>
      <div class="spell-chip-grid">
        <button
          v-for="spell in field.options.cantrips"
          :key="spell.ref"
          type="button"
          class="spell-chip"
          :class="{ selected: cantrips.includes(spell.ref) }"
          @click="toggle('cantrips', spell.ref)"
        >{{ spell.name }}</button>
      </div>
    </div>
    <div class="spell-pick-group">
      <h4>{{ t('bookOfShadowsRituals', { chosen: rituals.length, total: field.ritual_count }) }}</h4>
      <div class="spell-chip-grid">
        <button
          v-for="spell in field.options.rituals"
          :key="spell.ref"
          type="button"
          class="spell-chip"
          :class="{ selected: rituals.includes(spell.ref) }"
          @click="toggle('rituals', spell.ref)"
        >{{ spell.name }}</button>
      </div>
    </div>
    <p v-if="partial" class="rest-options-help" data-testid="book-of-shadows-partial">
      {{ t('bookOfShadowsPartial') }}
    </p>
  </fieldset>
</template>

<style scoped>
.rest-book-of-shadows {
  display: grid;
  gap: 7px;
  margin: 0;
  padding: 9px 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
}
.rest-book-of-shadows legend {
  padding: 0 5px;
  color: var(--df-text-muted);
  font-size: 12px;
}
.rest-options-help {
  margin: 0;
  color: var(--df-text-muted);
  font-size: 12px;
}
.spell-pick-group {
  display: grid;
  gap: 6px;
}
.spell-pick-group h4 {
  margin: 0;
  font-size: 13px;
}
.spell-chip-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.spell-chip {
  padding: 5px 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 999px;
  background: transparent;
  color: var(--df-text);
  font-size: 12px;
  cursor: pointer;
}
.spell-chip:hover {
  border-color: var(--df-accent);
}
.spell-chip.selected {
  border-color: var(--df-accent);
  background: color-mix(in srgb, var(--df-accent) 18%, transparent);
  color: var(--df-accent-strong);
}
</style>
