<script setup lang="ts">
import { computed } from 'vue'
import { AlertTriangle, Compass } from 'lucide-vue-next'
import AdventureLanguageHint from '@/features/create/AdventureLanguageHint.vue'
import CreatePreviewPanel from '@/features/create/CreatePreviewPanel.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSectionLink from '@/components/ui/DfSectionLink.vue'
import type { RuleSummary, WorldSummary } from '@/api/types'
import {
  adventureKey,
  adventureMatchesRule,
  type AdventureIssueKey,
  type AdventureSummary,
} from '@/features/create/adventureSelection'
import { useCreationPreview, type CreationPreviewController } from '@/features/create/useCreationPreview'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  catalogue: AdventureSummary[]
  selectedKey: string
  selectedAdventure?: AdventureSummary
  selectedRuleId?: string
  selectedWorldId?: string
  gameLanguage?: string
  creationPreview?: CreationPreviewController
  rules: RuleSummary[]
  worlds: WorldSummary[]
  issue: AdventureIssueKey
  loading: boolean
}>()

const emit = defineEmits<{
  'select-adventure': [key: string]
  'apply-compatible-rule': [ruleId: string]
  'apply-recommended-world': [worldId: string]
  'switch-free': []
}>()

const { locale, t } = useAppLocale()

const creationPreview = props.creationPreview || useCreationPreview({
  ruleId: computed(() => String(props.selectedRuleId || '')),
  worldId: computed(() => String(props.selectedWorldId || '')),
  adventureId: computed(() => String(props.selectedAdventure?.adventure_id || '')),
  adventureSourceKind: computed(() => String(props.selectedAdventure?.source_kind || '')),
  adventureSourceId: computed(() => String(props.selectedAdventure?.source_id || '')),
  requestedModules: computed(() => []),
  language: computed(() => String(props.gameLanguage || locale.value || '')),
  explicitCreateEnabled: false,
})

function worldIdOf(w: WorldSummary): string {
  return String(w.world_id || w.id || '')
}

function worldNameOf(w: WorldSummary): string {
  return String(w.world_name || w.name || w.id || '')
}

const adventureGroups = computed(() => {
  const groups: Array<{ key: string; label: string; items: AdventureSummary[] }> = []
  const builtin = props.catalogue.filter(item => item.source_kind === 'builtin' || (!item.source_kind && !item.custom))
  if (builtin.length) groups.push({ key: 'builtin', label: t('createAdventureBuiltinGroup'), items: builtin })
  const own = props.catalogue.filter(item => item.source_kind === 'user' || (!item.source_kind && item.custom))
  if (own.length) groups.push({ key: 'user', label: t('createAdventureUserGroup'), items: own })
  const byPlugin = new Map<string, AdventureSummary[]>()
  for (const item of props.catalogue) {
    if (item.source_kind !== 'plugin') continue
    const key = String(item.source_id || 'plugin')
    byPlugin.set(key, [...(byPlugin.get(key) || []), item])
  }
  for (const [key, items] of byPlugin) {
    groups.push({ key: `plugin:${key}`, label: key, items })
  }
  return groups
})

const compatibleRule = computed(() => {
  const adv = props.selectedAdventure
  return adv ? props.rules.find(rule => adventureMatchesRule(adv, rule)) || null : null
})

const recommendedWorldId = computed(() => props.selectedAdventure?.recommended_world_id || '')
const recommendedWorld = computed(() =>
  props.worlds.find(w => worldIdOf(w) === recommendedWorldId.value) || null,
)
const worldPolicyLabel = computed(() => {
  const adv = props.selectedAdventure
  if (!adv) return ''
  if (adv.world_policy === 'fixed' && recommendedWorldId.value) {
    return recommendedWorld.value
      ? `${t('adventurePolicyFixed')} · ${worldNameOf(recommendedWorld.value)}`
      : t('createAdventureNeedsWorld', { world: recommendedWorldId.value })
  }
  if (recommendedWorldId.value) {
    return t('createAdventureWorldRecommended', {
      world: recommendedWorld.value ? worldNameOf(recommendedWorld.value) : recommendedWorldId.value,
    })
  }
  return t('createAdventureWorldProvided')
})
</script>

<template>
  <div class="space-y-3">
    <DfSectionLink to="/adventures" :action-label="t('manageAndEdit')">
      <span>{{ t('adventuresLibrary') }}</span>
    </DfSectionLink>

    <select
      :value="selectedKey"
      :disabled="loading"
      class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)]"
      @change="emit('select-adventure', ($event.target as HTMLSelectElement).value)"
    >
      <option value="">{{ t('createAdventureChoose') }}</option>
      <optgroup v-for="group in adventureGroups" :key="group.key" :label="group.label">
        <option v-for="item in group.items" :key="adventureKey(item)" :value="adventureKey(item)">
          {{ item.name || item.title || item.adventure_id }}{{ item.required_rule_id ? ` · ${item.required_rule_name || item.required_rule_id}` : '' }}
        </option>
      </optgroup>
    </select>

    <div
      v-if="selectedAdventure"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-1.5 text-xs"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <strong class="text-[var(--text-primary)]">{{ selectedAdventure.name || selectedAdventure.title || selectedAdventure.adventure_id }}</strong>
        <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--accent-soft)] text-[11px] text-[var(--accent-strong)]">
          <Compass class="h-3 w-3" />
          <span>{{ worldPolicyLabel }}</span>
        </span>
        <span v-if="selectedAdventure.required_rule_id" class="px-2 py-0.5 rounded-md bg-[var(--warning-soft)] text-[11px] font-medium text-[var(--warning)]">
          {{ t('createAdventureRequiredRule', { rule: String(selectedAdventure.required_rule_name || selectedAdventure.required_rule_id) }) }}
        </span>
      </div>
      <AdventureLanguageHint
        :content-locale="selectedAdventure.content_locale"
        :supported-locales="selectedAdventure.supported_locales"
        :language="locale"
        :summary="selectedAdventure.summary || selectedAdventure.description"
      />
    </div>

    <p v-if="issue === 'adventureSelectionRequired'" class="text-xs text-[var(--text-muted)]">
      {{ t('adventureSelectionRequired') }}
    </p>
    <div
      v-else-if="issue"
      class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] p-3.5 space-y-2.5 text-xs"
      role="alert"
    >
      <div class="flex items-start gap-2 text-[var(--danger)] font-semibold">
        <AlertTriangle class="h-4 w-4 shrink-0 mt-0.5" />
        <span>{{ t(issue) }}</span>
      </div>
      <div class="flex flex-wrap gap-2">
        <DfButton v-if="compatibleRule" size="xs" variant="outline" @click="emit('apply-compatible-rule', compatibleRule.rule_id)">
          {{ t('adventureApplyCompatibleRule') }}
        </DfButton>
        <DfButton v-if="recommendedWorld" size="xs" variant="outline" @click="emit('apply-recommended-world', worldIdOf(recommendedWorld))">
          {{ t('adventureApplyRecommendedWorld') }}
        </DfButton>
        <DfButton size="xs" variant="ghost" @click="emit('switch-free')">
          {{ t('adventureUseFreePlay') }}
        </DfButton>
      </div>
    </div>

    <CreatePreviewPanel
      v-if="selectedAdventure && selectedRuleId"
      :support-status="creationPreview.supportStatus.value"
      :loading="creationPreview.loading.value"
      :preview="creationPreview.preview.value"
      :error-message="creationPreview.errorMessage.value"
      :can-confirm="creationPreview.canConfirm.value"
      :is-confirmed="creationPreview.isConfirmed.value"
      :needs-reconfirm="creationPreview.needsReconfirm.value"
      :explicit-create-ready="creationPreview.serverExplicitCreateEnabled.value"
      :stale-diffs="creationPreview.staleDiffs.value"
      @run-preview="creationPreview.runPreview"
      @confirm="creationPreview.confirmPreview"
    />
  </div>
</template>
