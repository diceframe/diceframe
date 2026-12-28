<script setup lang="ts">
import { Search } from 'lucide-vue-next'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import type { ContentLibraryTab, ContentPageMode, ContentRulesSubTab } from './useContentPages'

const props = defineProps<{
  mode: ContentPageMode
  rulesCount: number
  gameplaysCount: number
}>()

const libraryTab = defineModel<ContentLibraryTab>('libraryTab', { required: true })
const rulesSubTab = defineModel<ContentRulesSubTab>('rulesSubTab', { required: true })
const search = defineModel<string>('search', { required: true })
const langFilter = defineModel<string>('langFilter', { required: true })

const { t } = useAppLocale()

function libraryTabLabel(tab: ContentLibraryTab): string {
  if (tab === 'adventures') return t('contentTabAdventures')
  if (tab === 'worlds') return t('contentTabWorlds')
  if (tab === 'lorebooks') return t('contentTabLorebooks')
  if (tab === 'modules') return t('contentTabModules')
  return t('all')
}
</script>

<template>
  <!-- Shared Filter Bar -->
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div v-if="props.mode === 'library'" class="inline-flex flex-wrap rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1 text-xs">
      <button v-for="tab in (['all', 'adventures', 'worlds', 'lorebooks', 'modules'] as const)" :key="tab" type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="libraryTab === tab ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="libraryTab = tab">
        {{ libraryTabLabel(tab) }}
      </button>
    </div>
    <div v-else-if="props.mode === 'rules'" class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1 text-xs">
      <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="rulesSubTab === 'rules' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="rulesSubTab = 'rules'">{{ t('navRules') }} ({{ props.rulesCount }})</button>
      <button type="button" class="h-7 px-3 rounded-lg cursor-pointer" :class="rulesSubTab === 'gameplays' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)]'" @click="rulesSubTab = 'gameplays'">{{ t('rulesGameplayModes') }} ({{ props.gameplaysCount }})</button>
    </div>
    <div v-else />

    <div class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
      <div class="relative flex-1 min-w-[160px] sm:flex-none sm:w-56">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
        <input v-model="search" type="search" :placeholder="t('search')" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] pl-8 pr-3 text-[16px] sm:text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
      </div>
      <div v-if="props.mode === 'worlds' || props.mode === 'library'" class="w-28">
        <DfSelect v-model="langFilter" size="xs">
          <option value="">{{ t('all') }}</option>
          <option value="zh-CN">中文</option>
          <option value="en">EN</option>
        </DfSelect>
      </div>
    </div>
  </div>
</template>
