<script setup lang="ts">
import { computed, ref } from 'vue'
import { BookOpen, Check, Compass, Search } from 'lucide-vue-next'
import DfSectionLink from '@/components/ui/DfSectionLink.vue'
import type { LorebookCard, RuleSummary, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleDescription, resolveRuleTitle } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'

export type LorebookPolicy = 'world_default' | 'blank' | 'custom'

const props = defineProps<{
  section: 'worlds' | 'rules' | 'lorebooks'
  worlds?: WorldSummary[]
  selectedWorldId?: string
  rules?: RuleSummary[]
  selectedRuleId?: string
  lorebooks?: LorebookCard[]
  selectedLorebookIds?: string[]
  hasWorldDefaultLore?: boolean
  lorebookPolicy?: LorebookPolicy
}>()

const emit = defineEmits<{
  'select-world': [world: WorldSummary]
  'select-rule': [ruleId: string]
  'toggle-lorebook': [bookId: string]
  'update:lorebookPolicy': [policy: LorebookPolicy]
}>()

const { locale, t } = useAppLocale()
const { resolveCoverUrl } = useThemeState()

const query = ref('')

const filteredWorlds = computed(() => {
  const list = props.worlds || []
  const q = query.value.trim().toLowerCase()
  if (!q) return list
  return list.filter(w => `${w.name || ''} ${w.world_name || ''} ${w.description || ''}`.toLowerCase().includes(q))
})

const filteredRules = computed(() => {
  const list = props.rules || []
  const q = query.value.trim().toLowerCase()
  if (!q) return list
  return list.filter(r => {
    const title = resolveRuleTitle(r as unknown as Record<string, unknown>, locale.value, r.rule_id)
    const desc = resolveRuleDescription(r as unknown as Record<string, unknown>, locale.value)
    return `${title} ${desc} ${r.rule_id}`.toLowerCase().includes(q)
  })
})

const filteredLorebooks = computed(() => {
  const list = props.lorebooks || []
  const q = query.value.trim().toLowerCase()
  if (!q) return list
  return list.filter(b => `${b.name || ''} ${b.id || ''}`.toLowerCase().includes(q))
})

const totalCount = computed(() => {
  if (props.section === 'worlds') return (props.worlds || []).length
  if (props.section === 'rules') return (props.rules || []).length
  return (props.lorebooks || []).length
})

const showSearch = computed(() => totalCount.value > 6 || query.value.length > 0)
const policyOptions = computed<Array<{ value: LorebookPolicy; label: string }>>(() => {
  const opts: Array<{ value: LorebookPolicy; label: string }> = []
  if (props.hasWorldDefaultLore) {
    opts.push({ value: 'world_default', label: t('lorePolicyWorldDefault') })
  }
  opts.push({ value: 'blank', label: t('lorePolicyBlank') })
  opts.push({ value: 'custom', label: t('lorePolicyCustom') })
  return opts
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

    <div v-if="showSearch" class="relative max-w-xs">
      <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
      <input
        v-model="query"
        type="search"
        :placeholder="t('searchWorldsPlaceholder')"
        class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      />
    </div>

    <div v-if="filteredWorlds.length" class="flex flex-wrap gap-2 max-h-36 overflow-y-auto pr-1">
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

    <div v-if="showSearch" class="relative max-w-xs">
      <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
      <input
        v-model="query"
        type="search"
        :placeholder="t('searchRulesPlaceholder')"
        class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      />
    </div>

    <div v-if="filteredRules.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 max-h-[260px] overflow-y-auto pr-1">
      <button
        v-for="rule in filteredRules"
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

  <!-- LOREBOOKS POLICY & PICKER (Context-Aware for Template vs Custom World) -->
  <div v-else class="space-y-2.5">
    <DfSectionLink :to="{ name: 'lorebook', query: hasWorldDefaultLore && selectedWorldId ? { world: selectedWorldId } : {} }" :action-label="t('manageAndEdit')">
      <span>{{ t('lorebook') }}</span>
      <span v-if="lorebookPolicy === 'custom'" class="text-[11px] font-mono text-[var(--text-muted)]">({{ (selectedLorebookIds || []).length }} / {{ totalCount }})</span>
    </DfSectionLink>

    <!-- Clear Mutually-Exclusive Policy Bar -->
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

    <!-- Mode A: World Default Preview -->
    <div v-if="lorebookPolicy === 'world_default'" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 px-3.5 py-2.5 space-y-2 text-xs">
      <p class="text-[var(--text-secondary)]">{{ t('lorePolicyWorldDefaultHint') }}</p>
      <div v-if="(lorebooks || []).length" class="flex flex-wrap gap-1.5">
        <span
          v-for="b in lorebooks"
          :key="b.id"
          class="px-2 py-0.5 rounded-md border border-[var(--accent-border)]/50 bg-[var(--accent-soft)]/50 text-[11px] text-[var(--accent-strong)]"
        >
          {{ b.name }}
        </span>
      </div>
    </div>

    <!-- Mode B: Blank Start -->
    <p v-else-if="lorebookPolicy === 'blank'" class="text-xs text-[var(--text-muted)]">
      {{ t('lorePolicyBlankHint') }}
    </p>

    <!-- Mode C: Pick Books from Library -->
    <template v-else>
      <p class="text-xs text-[var(--text-muted)]">{{ t('lorePolicyCustomHint') }}</p>
      <div v-if="showSearch" class="relative max-w-xs">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
        <input
          v-model="query"
          type="search"
          :placeholder="t('searchLorebooksPlaceholder')"
          class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        />
      </div>
      <div v-if="filteredLorebooks.length" class="flex flex-wrap gap-2 max-h-32 overflow-y-auto pr-1">
        <label
          v-for="b in filteredLorebooks"
          :key="b.id"
          class="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs cursor-pointer transition-colors"
          :class="(selectedLorebookIds || []).includes(b.id) ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
        >
          <input type="checkbox" :checked="(selectedLorebookIds || []).includes(b.id)" class="accent-[var(--accent)]" @change="emit('toggle-lorebook', b.id)" />
          <span>{{ b.name }}</span>
        </label>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)]">{{ query ? t('noResults') : t('noLorebooksYet') }}</p>
    </template>
  </div>
</template>
