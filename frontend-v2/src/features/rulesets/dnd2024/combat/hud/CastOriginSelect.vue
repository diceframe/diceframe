<script setup lang="ts">
import { computed, watch } from 'vue'
import { useLocale } from '@/composables/useLocale'
import type { CastOriginOption } from './spellPayload'

/**
 * "Cast origin" row for the spell card (S0-F42).
 *
 * The server projects `cast_spell.origins` only while the caster holds a Gaze
 * of Two Minds link; an empty list means the row does not exist and the cast
 * starts from the caster. The value is the borrowed `origin_actor_id`, or `''`
 * for the caster's own space. A blocked origin stays visible with the server's
 * reason: it is the player's clue that the link creature is dead or too far,
 * and blocking it here keeps a cast the server must refuse off the dock.
 */
const props = defineProps<{ origins: CastOriginOption[]; modelValue: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const { t } = useLocale()

const options = computed(() => (Array.isArray(props.origins) ? props.origins : []))
// Return to the caster when the picked origin disappears or becomes blocked:
// keeping the stale id would only build a cast the server refuses.
watch(options, rows => {
  if (!props.modelValue) return
  const picked = rows.find(row => row.actor_id === props.modelValue)
  if (!picked || picked.available === false) emit('update:modelValue', '')
})
</script>

<template>
  <label v-if="options.length" data-testid="combat-cast-origin">
    {{ t('dndCastOrigin') }}
    <select
      data-testid="combat-cast-origin-select"
      :value="modelValue"
      @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
    >
      <option value="">{{ t('dndCastOriginSelf') }}</option>
      <option
        v-for="origin in options"
        :key="origin.actor_id"
        :value="origin.actor_id"
        :disabled="origin.available === false"
      >{{ origin.name }}</option>
    </select>
    <small
      v-for="origin in options.filter(row => row.blocked_reason)"
      :key="`blocked-${origin.actor_id}`"
      class="cast-origin-blocked"
      data-testid="combat-cast-origin-blocked"
    >{{ t('dndCastOriginBlocked', { name: origin.name, reason: origin.blocked_reason || '' }) }}</small>
  </label>
</template>

<style scoped>
.cast-origin-blocked { display: block; color: #ff9a8a; font-size: 12px; line-height: 1.5; }
</style>
