<script setup lang="ts">
import { computed, ref } from 'vue'
import { BookOpen, ChevronDown, ChevronUp, Eye, Globe, Layers, Loader2, RotateCcw, Search, Sparkles, X } from 'lucide-vue-next'
import DfSectionLink from '@/components/ui/DfSectionLink.vue'
import { lorebookApi } from '@/api/endpoints'
import type { LoreEntry, LorebookCard, WorldSummary } from '@/api/types'
import { groupLorebooksForCreate, type LorebookGroup } from '@/features/create/lorebookGrouping'
import { useAppLocale } from '@/lib/i18n'

export type LorebookPolicy = 'world_default' | 'blank' | 'custom'

const props = defineProps<{
  lorebooks?: LorebookCard[]
  worlds?: WorldSummary[]
  selectedLorebookIds?: string[]
  excludedDefaultLorebookIds?: string[]
  selectedWorldId?: string
  hasWorldDefaultLore?: boolean
  lorebookPolicy?: LorebookPolicy
}>()

const emit = defineEmits<{
  'toggle-lorebook': [bookId: string]
  'exclude-default-lorebook': [bookId: string]
  'restore-default-lorebooks': []
  'update:lorebookPolicy': [policy: LorebookPolicy]
}>()

const { t } = useAppLocale()
const query = ref('')
const expandedBookIds = ref<Record<string, boolean>>({})
const entriesCache = ref<Record<string, LoreEntry[]>>({})
const loadingEntries = ref<Record<string, boolean>>({})

const totalCount = computed(() => (props.lorebooks || []).length)
const showSearch = computed(() => totalCount.value > 4)
const excludedDefaultSet = computed(() => new Set(props.excludedDefaultLorebookIds || []))
const activeDefaultBooks = computed(() => (props.lorebooks || []).filter(b => !excludedDefaultSet.value.has(b.id)))
const excludedDefaultCount = computed(() => (props.lorebooks || []).filter(b => excludedDefaultSet.value.has(b.id)).length)

const policyOptions = computed<Array<{ value: LorebookPolicy; label: string }>>(() => {
  const opts: Array<{ value: LorebookPolicy; label: string }> = []
  if (props.hasWorldDefaultLore) {
    opts.push({ value: 'world_default', label: t('lorePolicyWorldDefault') })
  }
  opts.push({ value: 'blank', label: t('lorePolicyBlank') })
  opts.push({ value: 'custom', label: t('lorePolicyCustom') })
  return opts
})

const groupedBooks = computed<LorebookGroup[]>(() =>
  groupLorebooksForCreate(
    props.lorebooks || [],
    props.worlds || [],
    props.selectedWorldId || '',
    query.value,
  ),
)

function groupTitle(grp: LorebookGroup): string {
  if (grp.kind === 'current_world') return t('loreGroupCurrentWorld', { world: grp.worldName })
  if (grp.kind === 'world') return t('loreGroupWorld', { world: grp.worldName })
  if (grp.kind === 'global') return t('loreGroupGlobal')
  if (grp.kind === 'session') return t('loreGroupSession')
  return t('loreGroupUnbound')
}

async function togglePreview(bookId: string) {
  const next = !expandedBookIds.value[bookId]
  expandedBookIds.value = { ...expandedBookIds.value, [bookId]: next }
  if (!next || entriesCache.value[bookId] || loadingEntries.value[bookId]) return
  loadingEntries.value = { ...loadingEntries.value, [bookId]: true }
  try {
    const res = await lorebookApi.entries(bookId)
    entriesCache.value = { ...entriesCache.value, [bookId]: res.entries || [] }
  } catch {
    entriesCache.value = { ...entriesCache.value, [bookId]: [] }
  } finally {
    loadingEntries.value = { ...loadingEntries.value, [bookId]: false }
  }
}

function entryKeywords(entry: LoreEntry): string {
  const raw = entry.keywords
  if (!Array.isArray(raw) || !raw.length) return ''
  return raw.slice(0, 3).map(String).join(' · ')
}
</script>

<template>
  <div class="space-y-2.5">
    <DfSectionLink :to="{ name: 'lorebook', query: hasWorldDefaultLore && selectedWorldId ? { world: selectedWorldId } : {} }" :action-label="t('manageAndEdit')">
      <span>{{ t('lorebook') }}</span>
      <span v-if="lorebookPolicy === 'custom'" class="text-[11px] font-mono text-[var(--text-muted)]">({{ (selectedLorebookIds || []).length }} / {{ totalCount }})</span>
    </DfSectionLink>

    <!-- Policy Switcher -->
    <div class="inline-flex flex-wrap rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 gap-1 text-xs">
      <button
        v-for="opt in policyOptions"
        :key="opt.value"
        type="button"
        class="h-7 px-3 rounded-lg transition-colors cursor-pointer"
        :class="lorebookPolicy === opt.value
          ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold'
          : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
        @click="emit('update:lorebookPolicy', opt.value)"
      >
        {{ opt.label }}
      </button>
    </div>

    <!-- Mode A: World Default Preview (with temporary per-game exclusion) -->
    <div v-if="lorebookPolicy === 'world_default'" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 px-3.5 py-2.5 space-y-2 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-[var(--text-secondary)]">{{ t('lorePolicyWorldDefaultHint') }}</p>
        <div v-if="excludedDefaultCount > 0" class="inline-flex items-center gap-2 text-[11px]">
          <span class="text-[var(--warning)]">{{ t('loreDefaultExcludedHint', { count: excludedDefaultCount }) }}</span>
          <button
            type="button"
            class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium cursor-pointer hover:opacity-90"
            @click="emit('restore-default-lorebooks')"
          >
            <RotateCcw class="h-3 w-3" />
            <span>{{ t('loreRestoreDefaultBooks') }}</span>
          </button>
        </div>
      </div>
      <div v-if="activeDefaultBooks.length" class="space-y-1.5">
        <div
          v-for="b in activeDefaultBooks"
          :key="b.id"
          class="rounded-lg border border-[var(--accent-border)]/45 bg-[var(--accent-soft)]/30 px-2.5 py-1.5 space-y-1.5"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5 min-w-0">
              <BookOpen class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
              <span class="font-medium text-[var(--accent-strong)] truncate">{{ b.name }}</span>
              <span v-if="typeof b.entry_count === 'number'" class="text-[10.5px] font-mono text-[var(--text-muted)] shrink-0">
                {{ t('loreBookEntryCount', { count: b.entry_count }) }}
              </span>
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <button
                type="button"
                class="inline-flex items-center gap-1 text-[11px] text-[var(--text-secondary)] hover:text-[var(--accent-strong)] cursor-pointer"
                @click="togglePreview(b.id)"
              >
                <Eye class="h-3 w-3" />
                <span>{{ t('lorePreviewEntries') }}</span>
                <ChevronUp v-if="expandedBookIds[b.id]" class="h-3 w-3" />
                <ChevronDown v-else class="h-3 w-3" />
              </button>
              <button
                type="button"
                class="h-8 sm:h-6 px-2 sm:px-1.5 rounded-md border border-transparent text-[11px] text-[var(--text-muted)] hover:text-[var(--danger)] hover:border-[var(--danger)]/35 hover:bg-[var(--danger-soft)]/60 inline-flex items-center gap-0.5 cursor-pointer transition-colors"
                :title="t('loreExcludeForGameTitle')"
                :aria-label="t('loreExcludeForGameTitle')"
                @click="emit('exclude-default-lorebook', b.id)"
              >
                <X class="h-3 w-3" />
                <span class="hidden sm:inline">{{ t('loreExcludeForGame') }}</span>
              </button>
            </div>
          </div>
          <div v-if="expandedBookIds[b.id]" class="pt-1 border-t border-[var(--border-subtle)]/70">
            <p v-if="loadingEntries[b.id]" class="inline-flex items-center gap-1.5 text-[11px] text-[var(--text-muted)]">
              <Loader2 class="h-3 w-3 animate-spin" /><span>{{ t('loading') }}</span>
            </p>
            <div v-else-if="(entriesCache[b.id] || []).length" class="flex flex-wrap gap-1.5">
              <span
                v-for="e in (entriesCache[b.id] || []).slice(0, 12)"
                :key="e.id"
                :title="entryKeywords(e)"
                class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]"
              >
                {{ e.name || e.id }}
              </span>
              <span v-if="(entriesCache[b.id] || []).length > 12" class="text-[11px] text-[var(--text-muted)] self-center">
                +{{ (entriesCache[b.id] || []).length - 12 }}
              </span>
            </div>
            <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('loreNoEntriesInBook') }}</p>
          </div>
        </div>
      </div>
      <p v-else-if="excludedDefaultCount > 0" class="text-[11.5px] text-[var(--text-muted)] py-1">
        {{ t('loreDefaultAllExcludedHint') }}
      </p>
    </div>

    <!-- Mode B: Blank Start -->
    <p v-else-if="lorebookPolicy === 'blank'" class="text-xs text-[var(--text-muted)]">
      {{ t('lorePolicyBlankHint') }}
    </p>

    <!-- Mode C: Grouped Custom Lorebook Picker with Provenance & Entry Preview -->
    <template v-else>
      <p class="text-xs text-[var(--text-muted)]">{{ t('lorePolicyCustomHint') }}</p>
      <div v-if="showSearch" class="relative max-w-sm">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
        <input
          v-model="query"
          type="search"
          :placeholder="t('searchLorebooksByWorldPlaceholder')"
          class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        >
      </div>
      <div v-if="groupedBooks.length" class="space-y-3 lg:max-h-72 lg:overflow-y-auto pr-1">
        <section v-for="grp in groupedBooks" :key="grp.key" class="space-y-1.5">
          <div class="flex items-center gap-1.5 text-[11px] font-semibold text-[var(--text-muted)]">
            <Sparkles v-if="grp.kind === 'current_world'" class="h-3 w-3 text-[var(--accent-strong)]" />
            <Globe v-else-if="grp.kind === 'world' || grp.kind === 'global'" class="h-3 w-3 text-[var(--text-muted)]" />
            <Layers v-else class="h-3 w-3 text-[var(--text-muted)]" />
            <span>{{ groupTitle(grp) }}</span>
            <span class="font-mono opacity-75">({{ grp.books.length }})</span>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <div
              v-for="item in grp.books"
              :key="item.book.id"
              class="rounded-xl border p-2.5 text-xs transition-colors space-y-1.5"
              :class="(selectedLorebookIds || []).includes(item.book.id)
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/55'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--accent-border)]/70'"
            >
              <div class="flex items-start justify-between gap-2">
                <label class="flex items-start gap-2 min-w-0 flex-1 cursor-pointer">
                  <input
                    type="checkbox"
                    :checked="(selectedLorebookIds || []).includes(item.book.id)"
                    class="mt-0.5 accent-[var(--accent)] shrink-0"
                    @change="emit('toggle-lorebook', item.book.id)"
                  >
                  <div class="min-w-0 flex-1">
                    <div class="flex items-center gap-1.5 flex-wrap">
                      <span class="font-semibold text-[var(--text-primary)] truncate">{{ item.book.name }}</span>
                      <span v-if="item.isPrimary" class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] border border-[var(--accent-border)]/60 text-[10px] font-semibold text-[var(--accent-strong)]">
                        {{ t('lorePrimaryBadge') }}
                      </span>
                    </div>
                    <div class="flex items-center gap-2 mt-0.5 text-[10.5px] text-[var(--text-muted)] flex-wrap">
                      <span v-if="item.entryCount !== null" class="font-mono">{{ t('loreBookEntryCount', { count: item.entryCount }) }}</span>
                      <span v-if="item.allWorldNames.length > 1" class="truncate">{{ item.allWorldNames.join(' / ') }}</span>
                    </div>
                  </div>
                </label>
                <button
                  type="button"
                  class="h-6 px-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 text-[10.5px] text-[var(--text-secondary)] hover:text-[var(--accent-strong)] hover:border-[var(--accent-border)] inline-flex items-center gap-1 shrink-0 cursor-pointer"
                  :title="t('lorePreviewEntries')"
                  @click="togglePreview(item.book.id)"
                >
                  <Eye class="h-3 w-3" />
                  <ChevronUp v-if="expandedBookIds[item.book.id]" class="h-3 w-3" />
                  <ChevronDown v-else class="h-3 w-3" />
                </button>
              </div>
              <p v-if="item.description" class="text-[11px] text-[var(--text-muted)] line-clamp-2 pl-5">
                {{ item.description }}
              </p>
              <div v-if="expandedBookIds[item.book.id]" class="pt-1.5 mt-1 border-t border-[var(--border-subtle)]/70 pl-1">
                <p v-if="loadingEntries[item.book.id]" class="inline-flex items-center gap-1.5 text-[11px] text-[var(--text-muted)]">
                  <Loader2 class="h-3 w-3 animate-spin" /><span>{{ t('loading') }}</span>
                </p>
                <div v-else-if="(entriesCache[item.book.id] || []).length" class="flex flex-wrap gap-1">
                  <span
                    v-for="e in (entriesCache[item.book.id] || []).slice(0, 10)"
                    :key="e.id"
                    :title="entryKeywords(e)"
                    class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[10.5px] text-[var(--text-secondary)]"
                  >
                    {{ e.name || e.id }}
                  </span>
                  <span v-if="(entriesCache[item.book.id] || []).length > 10" class="text-[10.5px] text-[var(--text-muted)] self-center">
                    +{{ (entriesCache[item.book.id] || []).length - 10 }}
                  </span>
                </div>
                <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('loreNoEntriesInBook') }}</p>
              </div>
            </div>
          </div>
        </section>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)]">{{ query ? t('noResults') : t('noLorebooksYet') }}</p>
    </template>
  </div>
</template>
