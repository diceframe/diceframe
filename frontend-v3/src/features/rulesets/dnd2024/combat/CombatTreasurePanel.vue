<script setup lang="ts">
import { Gem } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetTreasureTable } from '@/features/rulesets/contracts/playContract'

defineProps<{
  tables: RulesetTreasureTable[]
  result: string
  busy?: boolean
}>()

const model = defineModel<string>({ required: true })
const emit = defineEmits<{ roll: [] }>()
const { t } = useAppLocale()
</script>

<template>
  <section
    v-if="tables.length"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2.5"
    data-testid="gm-treasure-table"
  >
    <div class="flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
      <Gem class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
      <span>{{ t('combatTreasureTitle') }}</span>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <DfSelect
        v-model="model"
        size="xs"
        :disabled="busy"
        :aria-label="t('combatTreasureTitle')"
        class="flex-1 min-w-[180px] rounded-lg"
      >
        <option v-for="table in tables" :key="table.table_ref" :value="table.table_ref">
          {{ table.name }}
        </option>
      </DfSelect>
      <DfButton size="xs" variant="primary" :disabled="busy || !model" :loading="busy" @click="emit('roll')">
        {{ t('combatTreasureRoll') }}
      </DfButton>
    </div>
    <p
      v-if="result"
      class="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-2 text-xs text-[var(--accent-strong)]"
      role="status"
    >
      <strong>{{ t('combatTreasureResult') }}:</strong> {{ result }}
    </p>
  </section>
</template>

<style scoped>
</style>
