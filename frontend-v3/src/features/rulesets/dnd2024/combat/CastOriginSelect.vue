<script setup lang="ts">
import { computed, watch } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import type { CastOriginOption } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  origins: CastOriginOption[]
}>()

const model = defineModel<string>({ required: true })
const { t } = useAppLocale()

const options = computed(() => (Array.isArray(props.origins) ? props.origins : []))
const blockedOrigins = computed(() => options.value.filter(row => row.blocked_reason))

watch(options, rows => {
  if (!model.value) return
  const picked = rows.find(row => row.actor_id === model.value)
  if (!picked || picked.available === false) model.value = ''
})
</script>

<template>
  <div v-if="options.length" class="space-y-1.5" data-testid="combat-cast-origin">
    <label class="block text-xs text-[var(--text-muted)] space-y-1">
      <span>{{ t('combatCastOrigin') }}</span>
      <select
        v-model="model"
        data-testid="combat-cast-origin-select"
        class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
      >
        <option value="">{{ t('combatCastOriginSelf') }}</option>
        <option
          v-for="origin in options"
          :key="origin.actor_id"
          :value="origin.actor_id"
          :disabled="origin.available === false"
        >
          {{ origin.name }}
        </option>
      </select>
    </label>
    <p
      v-for="origin in blockedOrigins"
      :key="`blocked-${origin.actor_id}`"
      class="text-[11px] text-[var(--danger)]"
      data-testid="combat-cast-origin-blocked"
    >
      {{ t('combatCastOriginBlocked', { name: origin.name, reason: origin.blocked_reason || '' }) }}
    </p>
  </div>
</template>

<style scoped>
</style>
