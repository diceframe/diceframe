<script setup lang="ts">
import { CheckSquare, LayoutGrid, List, Search } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { RuleSummary } from '@/api/types'
import { useAppLocale, type AppLocale } from '@/lib/i18n'
import { resolveRuleTitle } from '@/lib/ruleDisplay'
import type { CardSortBy, CardTab, CardViewMode } from './characterCardList'

const tab = defineModel<CardTab>('tab', { required: true })
const search = defineModel<string>('search', { required: true })
const rule = defineModel<string>('rule', { required: true })
const sort = defineModel<CardSortBy>('sort', { required: true })
const view = defineModel<CardViewMode>('view', { required: true })

defineProps<{
  cardsCount: number
  currentPlayersCount: number
  rules: RuleSummary[]
  locale: AppLocale
  batchMode: boolean
}>()

const emit = defineEmits<{
  'toggle-batch': []
}>()

const { t } = useAppLocale()

function setRule(raw: string | number) {
  rule.value = String(raw)
}

function setSort(raw: string | number) {
  const value = String(raw)
  if (value === 'recent' || value === 'name' || value === 'level') sort.value = value
}
</script>

<template>
  <!-- 3 Tabs & Filter/Sort/Batch Toolbar -->
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div class="inline-flex max-w-full overflow-x-auto df-no-scrollbar items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1">
      <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="tab === 'library' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="tab = 'library'">
        {{ t('sharedCharacterLibrary') }} ({{ cardsCount }})
      </button>
      <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="tab === 'current' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="tab = 'current'">
        {{ t('currentGameCharacters') }} ({{ currentPlayersCount }})
      </button>
      <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="tab === 'vault' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="tab = 'vault'">
        {{ t('localCardVault') }}
      </button>
    </div>

    <div v-if="tab === 'library'" class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
      <div class="relative w-full sm:w-56">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
        <DfInput v-model="search" type="search" :placeholder="t('characterLibrarySearch')" :aria-label="t('search')" class="h-8 rounded-lg pl-8 pr-3 text-xs" />
      </div>
      <DfSelect :model-value="rule" size="xs" class="h-8 min-w-0 max-w-full flex-1 sm:flex-none sm:w-auto rounded-lg pl-2 text-xs" :aria-label="t('rulesFilterLabel')" @update:model-value="setRule">
        <option value="">{{ t('all') }}</option>
        <option v-for="r in rules" :key="r.rule_id" :value="r.rule_id">{{ resolveRuleTitle(r as unknown as Record<string, unknown>, locale, r.rule_id) }}</option>
      </DfSelect>
      <DfSelect :model-value="sort" size="xs" class="h-8 min-w-0 max-w-full flex-1 sm:flex-none sm:w-auto rounded-lg pl-2 text-xs" :aria-label="t('characterSortLabel')" @update:model-value="setSort">
        <option value="recent">{{ t('sortRecent') }}</option>
        <option value="name">{{ t('sortName') }}</option>
        <option value="level">{{ t('cardSortLevel') }}</option>
      </DfSelect>
      <DfButton size="xs" :variant="batchMode ? 'accent-soft' : 'outline'" @click="emit('toggle-batch')">
        <CheckSquare class="h-3.5 w-3.5" /><span>{{ t('batchSelect') }}</span>
      </DfButton>
      <div class="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-0.5">
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center cursor-pointer" :class="view === 'grid' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'" :aria-label="t('overviewViewGrid')" :aria-pressed="view === 'grid'" @click="view = 'grid'"><LayoutGrid class="h-3.5 w-3.5" /></button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center cursor-pointer" :class="view === 'list' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'" :aria-label="t('overviewViewList')" :aria-pressed="view === 'list'" @click="view = 'list'"><List class="h-3.5 w-3.5" /></button>
      </div>
    </div>
  </div>
</template>
