<script setup lang="ts">
import { computed, ref } from 'vue'
import { BookOpen, Check, ChevronDown, ChevronUp, Compass, Search } from 'lucide-vue-next'
import DfSectionLink from '@/components/ui/DfSectionLink.vue'
import type { LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleDescription, resolveRuleTitle } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'

const props = defineProps<{
  section: 'worlds' | 'rules' | 'lorebooks'
  worlds?: WorldSummary[]
  selectedWorldId?: string
  rules?: RuleSummary[]
  selectedRuleId?: string
  lorebooks?: LorebookCard[]
  selectedLorebookIds?: string[]
}>()

const emit = defineEmits<{
  'select-world': [world: WorldSummary]
  'select-rule': [ruleId: string]
  'toggle-lorebook': [bookId: string]
}>()

const { locale, t } = useAppLocale()
const { resolveCoverUrl } = useThemeState()

const query = ref('')
const expanded = ref(false)

const sortedWorlds = computed(() => {
  const list = props.worlds || []
  const q = query.value.trim().toLowerCase()
  const filtered = q
    ? list.filter(w => `${w.name || ''} ${w.world_name || ''} ${w.description || ''}`.toLowerCase().includes(q))
    : list
  return [...filtered].sort((a, b) => {
    const aSel = String(a.id || a.world_id) === props.selectedWorldId ? 1 : 0
    const bSel = String(b.id || b.world_id) === props.selectedWorldId ? 1 : 0
    return bSel - aSel
  })
})

const sortedRules = computed(() => {
  const list = props.rules || []
  const q = query.value.trim().toLowerCase()
  const filtered = q
    ? list.filter(r => {
      const title = resolveRuleTitle(r as unknown as Record<string, unknown>, locale.value, r.rule_id)
      const desc = resolveRuleDescription(r as unknown as Record<string, unknown>, locale.value)
      return `${title} ${desc} ${r.rule_id}`.toLowerCase().includes(q)
    })
    : list
  return [...filtered].sort((a, b) => {
    const aSel = a.rule_id === props.selectedRuleId ? 1 : 0
    const bSel = b.rule_id === props.selectedRuleId ? 1 : 0
    return bSel - aSel
  })
})

const sortedLorebooks = computed(() => {
  const list = props.lorebooks || []
  const selected = new Set(props.selectedLorebookIds || [])
  const q = query.value.trim().toLowerCase()
  const filtered = q
    ? list.filter(b => `${b.name || ''} ${b.id || ''}`.toLowerCase().includes(q))
    : list
  return [...filtered].sort((a, b) => (selected.has(b.id) ? 1 : 0) - (selected.has(a.id) ? 1 : 0))
})

const totalCount = computed(() => {
  if (props.section === 'worlds') return (props.worlds || []).length
  if (props.section === 'rules') return (props.rules || []).length
  return (props.lorebooks || []).length
})

const showSearch = computed(() => totalCount.value > 6 || query.value.length > 0)
const showExpandToggle = computed(() => {
  if (props.section === 'rules') return sortedRules.value.length > 6
  if (props.section === 'worlds') return sortedWorlds.value.length > 8
  return sortedLorebooks.value.length > 8
})
</script>

<template>
  <!-- WORLD TEMPLATES PICKER -->
  <div v-if="section === 'worlds'" class="space-y-2">
    <DfSectionLink to="/worlds" :action-label="t('manageAndEdit')">
      <Compass class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
      <span>{{ t('worldsTitle') }}</span>
      <span v-if="totalCount" class="text-[11px] font-mono text-[var(--text-muted)]">({{ totalCount }})</span>
    </DfSectionLink>

    <div v-if="showSearch" class="flex items-center gap-2">
      <div class="relative flex-1 max-w-xs">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
        <input
          v-model="query"
          type="search"
          :placeholder="t('searchWorldsPlaceholder')"
          class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        />
      </div>
      <button
        v-if="showExpandToggle"
        type="button"
        class="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--accent-strong)] inline-flex items-center gap-1 cursor-pointer shrink-0"
        @click="expanded = !expanded"
      >
        <span>{{ expanded ? t('collapseItems') : t('showAllItems', { count: sortedWorlds.length }) }}</span>
        <ChevronUp v-if="expanded" class="h-3.5 w-3.5" />
        <ChevronDown v-else class="h-3.5 w-3.5" />
      </button>
    </div>

    <div
      v-if="sortedWorlds.length"
      class="flex flex-wrap gap-2 pr-1"
      :class="expanded ? '' : 'max-h-36 overflow-y-auto'"
    >
      <button
        v-for="w in sortedWorlds"
        :key="String(w.id || w.world_id)"
        type="button"
        class="h-8 px-3 rounded-lg border text-xs font-medium cursor-pointer transition-colors max-w-full truncate"
        :class="selectedWorldId === String(w.id || w.world_id)
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
        @click="emit('select-world', w)"
      >
        {{ w.name || w.world_name }}
      </button>
    </div>
    <p v-else-if="query" class="text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
  </div>

  <!-- RULESETS PICKER -->
  <div v-else-if="section === 'rules'" class="space-y-2.5">
    <DfSectionLink to="/rules" :action-label="t('manageAndEdit')">
      <BookOpen class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
      <span>{{ t('ruleset') }}</span>
      <span v-if="totalCount" class="text-[11px] font-mono text-[var(--text-muted)]">({{ totalCount }})</span>
    </DfSectionLink>

    <div v-if="showSearch" class="flex items-center gap-2">
      <div class="relative flex-1 max-w-xs">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
        <input
          v-model="query"
          type="search"
          :placeholder="t('searchRulesPlaceholder')"
          class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        />
      </div>
      <button
        v-if="showExpandToggle"
        type="button"
        class="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--accent-strong)] inline-flex items-center gap-1 cursor-pointer shrink-0"
        @click="expanded = !expanded"
      >
        <span>{{ expanded ? t('collapseItems') : t('showAllItems', { count: sortedRules.length }) }}</span>
        <ChevronUp v-if="expanded" class="h-3.5 w-3.5" />
        <ChevronDown v-else class="h-3.5 w-3.5" />
      </button>
    </div>

    <div
      v-if="sortedRules.length"
      class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 pr-1"
      :class="expanded ? '' : 'max-h-[248px] overflow-y-auto'"
    >
      <button
        v-for="rule in sortedRules"
        :key="rule.rule_id"
        type="button"
        class="df-on-media group relative rounded-xl overflow-hidden border min-h-[104px] p-3.5 text-left flex flex-col justify-between transition-all cursor-pointer"
        :class="selectedRuleId === rule.rule_id ? 'border-[var(--accent-strong)] ring-2 ring-[var(--accent-soft)]' : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]'"
        @click="emit('select-rule', rule.rule_id)"
      >
        <div class="pointer-events-none absolute inset-0 bg-cover bg-center opacity-50 transition-transform duration-500 group-hover:scale-105" :style="{ backgroundImage: `url('${resolveCoverUrl(null, rule.rule_id)}')` }" />
        <div class="pointer-events-none absolute inset-0" style="background: linear-gradient(180deg, rgba(10,14,24,0.55) 0%, rgba(10,14,24,0.92) 100%);" />
        <div class="relative z-10 flex items-center justify-between gap-2">
          <strong class="df-display text-sm font-bold text-white">{{ resolveRuleTitle(rule as unknown as Record<string, unknown>, locale, rule.rule_id) }}</strong>
          <span v-if="selectedRuleId === rule.rule_id" class="h-5 w-5 rounded-full bg-[var(--accent)] text-[var(--accent-fg)] grid place-items-center shrink-0">
            <Check class="h-3 w-3" />
          </span>
        </div>
        <p class="relative z-10 text-[11px] text-slate-300/85 line-clamp-2 mt-1.5">{{ resolveRuleDescription(rule as unknown as Record<string, unknown>, locale) || rule.rule_id }}</p>
      </button>
    </div>
    <p v-else-if="query" class="text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
  </div>

  <!-- LOREBOOKS CHECKLIST PICKER -->
  <div v-else class="space-y-2">
    <DfSectionLink :to="{ name: 'lorebook', query: selectedWorldId ? { world: selectedWorldId } : {} }" :action-label="t('manageAndEdit')">
      <span>{{ t('lorebook') }}</span>
      <span class="text-[11px] font-mono text-[var(--text-muted)]">({{ (selectedLorebookIds || []).length }} / {{ totalCount }})</span>
    </DfSectionLink>

    <div v-if="showSearch" class="flex items-center gap-2">
      <div class="relative flex-1 max-w-xs">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
        <input
          v-model="query"
          type="search"
          :placeholder="t('searchLorebooksPlaceholder')"
          class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        />
      </div>
      <button
        v-if="showExpandToggle"
        type="button"
        class="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--accent-strong)] inline-flex items-center gap-1 cursor-pointer shrink-0"
        @click="expanded = !expanded"
      >
        <span>{{ expanded ? t('collapseItems') : t('showAllItems', { count: sortedLorebooks.length }) }}</span>
        <ChevronUp v-if="expanded" class="h-3.5 w-3.5" />
        <ChevronDown v-else class="h-3.5 w-3.5" />
      </button>
    </div>

    <div
      v-if="sortedLorebooks.length"
      class="flex flex-wrap gap-2 pr-1"
      :class="expanded ? '' : 'max-h-32 overflow-y-auto'"
    >
      <label
        v-for="b in sortedLorebooks"
        :key="b.id"
        class="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs cursor-pointer transition-colors"
        :class="(selectedLorebookIds || []).includes(b.id) ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
      >
        <input type="checkbox" :checked="(selectedLorebookIds || []).includes(b.id)" class="accent-[var(--accent)]" @change="emit('toggle-lorebook', b.id)" />
        <span>{{ b.name }}</span>
      </label>
    </div>
    <p v-else class="text-xs text-[var(--text-muted)]">{{ query ? t('noResults') : t('noLorebooksYet') }}</p>
  </div>
</template>
