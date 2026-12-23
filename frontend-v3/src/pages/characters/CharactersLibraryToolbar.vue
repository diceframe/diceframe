<script setup lang="ts">
import { CheckSquare, LayoutGrid, List, Search } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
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
</script>

<template>
  <!-- 3 Tabs & Filter/Sort/Batch Toolbar -->
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div class="inline-flex items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1">
      <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="tab === 'library' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="tab = 'library'">
        {{ t('sharedCharacterLibrary') }} ({{ cardsCount }})
      </button>
      <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="tab === 'current' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="tab = 'current'">
        {{ t('currentGameCharacters') }} ({{ currentPlayersCount }})
      </button>
      <button type="button" class="h-8 px-3 rounded-lg text-xs font-semibold cursor-pointer" :class="tab === 'vault' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="tab = 'vault'">
        {{ t('localCardVault') }}
      </button>
    </div>

    <div v-if="tab === 'library'" class="flex flex-wrap items-center gap-2">
      <div class="relative w-48 sm:w-56">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
        <input v-model="search" type="search" :placeholder="t('characterLibrarySearch')" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
      </div>
      <select v-model="rule" class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]">
        <option value="">{{ t('all') }}</option>
        <option v-for="r in rules" :key="r.rule_id" :value="r.rule_id">{{ resolveRuleTitle(r as unknown as Record<string, unknown>, locale, r.rule_id) }}</option>
      </select>
      <select v-model="sort" class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]">
        <option value="recent">{{ t('sortRecent') }}</option>
        <option value="name">{{ t('sortName') }}</option>
        <option value="level">{{ t('cardSortLevel') }}</option>
      </select>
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
