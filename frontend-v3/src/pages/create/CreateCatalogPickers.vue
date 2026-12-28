<script setup lang="ts">
import { computed, ref } from 'vue'
import { AlertTriangle, BookOpen, Check, Compass, Dices, Search } from 'lucide-vue-next'
import DfSectionLink from '@/components/ui/DfSectionLink.vue'
import DfSegmented from '@/components/ui/DfSegmented.vue'
import CreateLorebookPicker, { type LorebookPolicy } from './CreateLorebookPicker.vue'
import { countRuleSources, matchesRuleSource, type RuleSourceFilter } from './ruleFilter'
import type { LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { classifyRuleExperience, type RulePlaystyle } from '@/features/create/onboardingCatalog'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleDescription, resolveRuleTitle } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'

export type { LorebookPolicy }

const props = defineProps<{
  section: 'worlds' | 'rules' | 'lorebooks'
  worlds?: WorldSummary[]
  selectedWorldId?: string
  rules?: RuleSummary[]
  selectedRuleId?: string
  lorebooks?: LorebookCard[]
  selectedLorebookIds?: string[]
  excludedDefaultLorebookIds?: string[]
  hasWorldDefaultLore?: boolean
  lorebookPolicy?: LorebookPolicy
}>()

const emit = defineEmits<{
  'select-world': [world: WorldSummary]
  'select-rule': [ruleId: string]
  'toggle-lorebook': [bookId: string]
  'exclude-default-lorebook': [bookId: string]
  'restore-default-lorebooks': []
  'update:lorebookPolicy': [policy: LorebookPolicy]
}>()

const { locale, t } = useAppLocale()
const { resolveCoverUrl } = useThemeState()

const query = ref('')
const sourceFilter = ref<RuleSourceFilter>('all')
const styleFilter = ref<'all' | RulePlaystyle>('all')

const filteredWorlds = computed(() => {
  const list = props.worlds || []
  const q = query.value.trim().toLowerCase()
  if (!q) return list
  return list.filter(w => `${w.name || ''} ${w.world_name || ''} ${w.description || ''}`.toLowerCase().includes(q))
})

const ruleMetaMap = computed(() => {
  const map = new Map<string, ReturnType<typeof classifyRuleExperience>>()
  for (const r of props.rules || []) map.set(r.rule_id, classifyRuleExperience(r, locale.value))
  return map
})

const ruleSourceOptions = computed(() => {
  const counts = countRuleSources(props.rules || [])
  return [
    { id: 'all', label: `${t('ruleSourceAll')} (${counts.all})` },
    { id: 'builtin', label: `${t('ruleSourceBuiltin')} (${counts.builtin})` },
    { id: 'community', label: `${t('ruleSourceCommunity')} (${counts.community})` },
  ]
})

const selectedRuleMeta = computed(() =>
  props.selectedRuleId ? ruleMetaMap.value.get(props.selectedRuleId) || null : null,
)

const filteredRules = computed(() => {
  const list = props.rules || []
  const q = query.value.trim().toLowerCase()
  return list.filter((r) => {
    if (!matchesRuleSource(r, sourceFilter.value)) return false
    if (styleFilter.value !== 'all' && ruleMetaMap.value.get(r.rule_id)?.playstyle !== styleFilter.value) {
      return false
    }
    if (!q) return true
    const title = resolveRuleTitle(r as unknown as Record<string, unknown>, locale.value, r.rule_id)
    const desc = resolveRuleDescription(r as unknown as Record<string, unknown>, locale.value)
    return `${title} ${desc} ${r.rule_id} ${r.plugin_name || ''}`.toLowerCase().includes(q)
  })
})

function ruleSourceBadge(rule: RuleSummary): string {
  const packName = String(rule.plugin_name || '').trim()
  if (packName) return packName
  const pluginId = String(rule.plugin_id || '').trim()
  if (pluginId) return pluginId
  if (rule.custom) return t('ruleSourceCustomTag')
  return ''
}

function tierBadgeClass(tier: string): string {
  if (tier === 'tactical') return 'bg-rose-500/25 border-rose-300/40 text-rose-200'
  if (tier === 'classic') return 'bg-amber-500/25 border-amber-300/40 text-amber-200'
  return 'bg-emerald-500/25 border-emerald-300/40 text-emerald-200'
}

const totalCount = computed(() => {
  if (props.section === 'worlds') return (props.worlds || []).length
  if (props.section === 'rules') return (props.rules || []).length
  return (props.lorebooks || []).length
})

const showSearch = computed(() => totalCount.value > 6 || query.value.length > 0)
</script>

<template>
  <!-- WORLD TEMPLATES PICKER -->
  <div v-if="section === 'worlds'" class="space-y-2">
    <DfSectionLink to="/worlds" :action-label="t('manageAndEdit')">
      <Compass class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
      <span>{{ t('worldsTitle') }}</span>
      <span v-if="totalCount" class="text-[11px] font-mono text-[var(--text-muted)]">({{ totalCount }})</span>
    </DfSectionLink>
    <div v-if="showSearch" class="relative max-w-xs">
      <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
      <input
        v-model="query"
        type="search"
        :placeholder="t('searchWorldsPlaceholder')"
        class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      />
    </div>

    <div v-if="filteredWorlds.length" class="flex flex-wrap gap-2 lg:max-h-36 lg:overflow-y-auto pr-1">
      <button
        v-for="w in filteredWorlds"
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
    <div class="flex flex-wrap items-center gap-x-3 gap-y-1.5">
      <DfSegmented
        :model-value="sourceFilter"
        :options="ruleSourceOptions"
        size="sm"
        :aria-label="t('ruleSourceAll')"
        @update:model-value="sourceFilter = $event as RuleSourceFilter"
      />
      <span class="hidden sm:inline-block h-4 w-px bg-[var(--border-subtle)]" aria-hidden="true" />
      <div class="inline-flex flex-wrap items-center gap-1.5">
        <button
          v-for="tab in ([
            { id: 'all' as const, label: t('ruleFilterAll') },
            { id: 'story' as const, label: t('ruleStyleStory') },
            { id: 'combat' as const, label: t('ruleStyleCombat') },
            { id: 'investigation' as const, label: t('ruleStyleInvestigation') },
          ])"
          :key="tab.id"
          type="button"
          :aria-pressed="styleFilter === tab.id"
          class="h-7 px-2.5 rounded-full border text-[11px] font-medium transition-colors cursor-pointer"
          :class="styleFilter === tab.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="styleFilter = tab.id"
        >
          {{ tab.label }}
        </button>
      </div>
    </div>

    <div v-if="showSearch" class="relative max-w-xs">
      <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
      <input
        v-model="query"
        type="search"
        :placeholder="t('searchRulesPlaceholder')"
        class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      />
    </div>

    <div v-if="filteredRules.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 lg:max-h-[260px] lg:overflow-y-auto pr-1">
      <button
        v-for="rule in filteredRules"
        :key="rule.rule_id"
        type="button"
        class="df-on-media group relative rounded-xl overflow-hidden border min-h-[104px] p-3.5 text-left flex flex-col justify-between transition-all cursor-pointer"
        :class="selectedRuleId === rule.rule_id ? 'border-[var(--accent-strong)] ring-2 ring-[var(--accent-soft)]' : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]'"
        @click="emit('select-rule', rule.rule_id)"
      >
        <div class="pointer-events-none absolute inset-0 bg-cover bg-center opacity-50 transition-transform duration-500 group-hover:scale-105" :style="{ backgroundImage: `url('${resolveCoverUrl(null, rule.rule_id)}')` }" />
        <div class="pointer-events-none absolute inset-0" style="background: var(--catalog-picker-scrim);" />
        <div class="relative z-10 flex items-center justify-between gap-2">
          <strong class="df-display text-sm font-bold text-white">{{ resolveRuleTitle(rule as unknown as Record<string, unknown>, locale, rule.rule_id) }}</strong>
          <span v-if="selectedRuleId === rule.rule_id" class="h-5 w-5 rounded-full bg-[var(--accent)] text-[var(--accent-fg)] grid place-items-center shrink-0">
            <Check class="h-3 w-3" />
          </span>
        </div>
        <div v-if="ruleMetaMap.get(rule.rule_id)" class="relative z-10 flex flex-wrap items-center gap-1 mt-1">
          <span
            class="px-1.5 py-0.5 rounded-full border text-[9.5px] font-semibold"
            :class="tierBadgeClass(ruleMetaMap.get(rule.rule_id)!.tier)"
          >
            {{ t(ruleMetaMap.get(rule.rule_id)!.tierLabelKey) }}
          </span>
          <span class="px-1.5 py-0.5 rounded-full bg-black/50 border border-white/15 text-[9.5px] text-slate-200">
            {{ t(ruleMetaMap.get(rule.rule_id)!.playstyleLabelKey) }}
          </span>
          <span
            v-if="ruleSourceBadge(rule)"
            class="px-1.5 py-0.5 rounded-full bg-sky-500/25 border border-sky-300/40 text-[9.5px] text-sky-100 truncate max-w-[140px]"
          >
            {{ ruleSourceBadge(rule) }}
          </span>
        </div>
        <p class="relative z-10 text-[11px] text-slate-300/85 line-clamp-2 mt-1.5">{{ resolveRuleDescription(rule as unknown as Record<string, unknown>, locale) || rule.rule_id }}</p>
      </button>
    </div>
    <p v-else-if="query || styleFilter !== 'all' || sourceFilter !== 'all'" class="text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>

    <div
      v-if="selectedRuleMeta"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3.5 py-2.5 space-y-1 text-[11.5px]"
    >
      <div class="flex flex-wrap items-center gap-2 text-[var(--text-primary)] font-medium">
        <Dices class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
        <span>{{ t(selectedRuleMeta.playstyleLabelKey) }} · {{ selectedRuleMeta.diceHintText || t(selectedRuleMeta.diceHintKey) }}</span>
      </div>
      <p
        v-if="selectedRuleMeta.cautionText || selectedRuleMeta.cautionKey"
        class="inline-flex items-start gap-1.5 text-[11px] text-[var(--warning)]"
      >
        <AlertTriangle class="h-3.5 w-3.5 shrink-0 mt-0.5" />
        <span>{{ selectedRuleMeta.cautionText || t(selectedRuleMeta.cautionKey!) }}</span>
      </p>
    </div>
  </div>

  <!-- LOREBOOKS POLICY & GROUPED PICKER -->
  <CreateLorebookPicker
    v-else
    :lorebooks="lorebooks"
    :worlds="worlds"
    :selected-lorebook-ids="selectedLorebookIds"
    :excluded-default-lorebook-ids="excludedDefaultLorebookIds"
    :selected-world-id="selectedWorldId"
    :has-world-default-lore="hasWorldDefaultLore"
    :lorebook-policy="lorebookPolicy"
    @toggle-lorebook="emit('toggle-lorebook', $event)"
    @exclude-default-lorebook="emit('exclude-default-lorebook', $event)"
    @restore-default-lorebooks="emit('restore-default-lorebooks')"
    @update:lorebook-policy="emit('update:lorebookPolicy', $event)"
  />
</template>
