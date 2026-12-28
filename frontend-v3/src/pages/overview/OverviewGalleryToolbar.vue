<script setup lang="ts">
import { CheckSquare, Download, LayoutGrid, List, Search, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

const search = defineModel<string>('search', { required: true })
const status = defineModel<'all' | 'active' | 'paused'>('status', { required: true })
const sort = defineModel<'recent' | 'oldest' | 'name' | 'round'>('sort', { required: true })

defineProps<{
  viewMode: 'grid' | 'list'
  batchMode: boolean
  selectedCount: number
  hasGames: boolean
  canExportAll: boolean
  exportingAll: boolean
}>()

const emit = defineEmits<{
  'select-all': []
  'invert-selection': []
  'clear-selection': []
  'batch-delete': []
  'toggle-batch': []
  'export-all': []
  'set-view-mode': [mode: 'grid' | 'list']
}>()

const { t } = useAppLocale()
</script>

<template>
  <!-- Campaign Gallery Toolbar with Sort + Full Batch Controls + Export All -->
  <div class="df-glass-panel flex flex-wrap items-center justify-between gap-3 rounded-xl p-3">
    <div class="flex flex-wrap items-center gap-2.5 flex-1 min-w-0 sm:min-w-[240px]">
      <div class="relative w-full sm:w-56 sm:flex-1 sm:max-w-[340px]">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
        <input
          v-model="search"
          type="search"
          :placeholder="`${t('search')}…`"
          class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 pl-9 pr-3 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)]"
        />
      </div>

      <div class="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 p-0.5">
        <button
          v-for="tab in (['all', 'active', 'paused'] as const)"
          :key="tab"
          type="button"
          class="h-9 sm:h-8 px-3 rounded-md text-xs font-medium transition-colors cursor-pointer"
          :class="status === tab
            ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold'
            : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="status = tab"
        >
          {{ tab === 'all' ? t('all') : tab === 'active' ? t('running') : t('paused') }}
        </button>
      </div>

      <div class="w-36 shrink-0">
        <DfSelect v-model="sort" size="sm">
          <option value="recent">{{ t('sortRecent') }}</option>
          <option value="oldest">{{ t('sortOldest') }}</option>
          <option value="name">{{ t('sortName') }}</option>
          <option value="round">{{ t('sortRound') }}</option>
        </DfSelect>
      </div>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <template v-if="batchMode">
        <DfButton size="xs" variant="outline" @click="emit('select-all')">{{ t('selectAll') }}</DfButton>
        <DfButton size="xs" variant="outline" @click="emit('invert-selection')">{{ t('invertSelection') }}</DfButton>
        <DfButton size="xs" variant="ghost" @click="emit('clear-selection')">{{ t('clearSelection') }}</DfButton>
        <DfButton v-if="selectedCount" size="xs" variant="danger" @click="emit('batch-delete')">
          <Trash2 class="h-3.5 w-3.5" />
          <span>{{ t('deleteSelected') }} ({{ selectedCount }})</span>
        </DfButton>
      </template>
      <DfButton
        v-if="hasGames"
        size="xs"
        :variant="batchMode ? 'primary' : 'outline'"
        @click="emit('toggle-batch')"
      >
        <CheckSquare class="h-3.5 w-3.5" />
        <span>{{ batchMode ? t('cancel') : t('batchSelect') }}</span>
      </DfButton>
      <DfButton
        v-if="!batchMode && canExportAll"
        size="xs"
        variant="outline"
        :aria-label="t('exportAll')"
        :loading="exportingAll"
        @click="emit('export-all')"
      >
        <Download class="h-3.5 w-3.5" />
        <span class="hidden sm:inline">{{ t('exportAll') }}</span>
      </DfButton>

      <div class="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 p-0.5">
        <button
          type="button"
          class="h-9 w-9 sm:h-8 sm:w-8 rounded-md grid place-items-center transition-colors cursor-pointer"
          :class="viewMode === 'grid' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          :aria-label="t('overviewViewGrid')"
          :aria-pressed="viewMode === 'grid'"
          @click="emit('set-view-mode', 'grid')"
        >
          <LayoutGrid class="h-4 w-4" />
        </button>
        <button
          type="button"
          class="h-9 w-9 sm:h-8 sm:w-8 rounded-md grid place-items-center transition-colors cursor-pointer"
          :class="viewMode === 'list' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          :aria-label="t('overviewViewList')"
          :aria-pressed="viewMode === 'list'"
          @click="emit('set-view-mode', 'list')"
        >
          <List class="h-4 w-4" />
        </button>
      </div>
    </div>
  </div>
</template>
