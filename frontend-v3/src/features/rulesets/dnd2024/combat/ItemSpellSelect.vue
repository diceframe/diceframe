<script setup lang="ts">
import { useAppLocale } from '@/lib/i18n'
import { itemSpellKey, type ItemSpellRow } from './combatSupport'

defineProps<{
  spells?: ItemSpellRow[]
}>()

const spell = defineModel<string>('spell', { required: true })
const { t } = useAppLocale()
</script>

<template>
  <label v-if="spells?.length" class="block text-xs text-[var(--text-muted)] space-y-1">
    <span>{{ t('combatItemSpellLabel') }}</span>
    <select
      v-model="spell"
      data-testid="item-spell-select"
      class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]"
    >
      <option v-for="row in spells" :key="itemSpellKey(row)" :value="itemSpellKey(row)">
        {{ row.name || row.spell }}
        {{ row.slot_level ? ` · Lv.${row.slot_level}` : '' }}
        {{ row.charge_cost ? ` · ${row.charge_cost} ${t('combatItemChargeUnit')}` : '' }}
      </option>
    </select>
  </label>
</template>

<style scoped>
</style>
