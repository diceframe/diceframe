<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Code2, Dices, Eye, Plus, Sliders, Trash2 } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTabs from '@/components/ui/DfTabs.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import type { RuleCapabilitiesResponse } from '@/api/modules/catalog'
import {
  buildSampleAttributes,
  defaultCheckMechanicForDice,
  evaluateEngineHpFormula,
  simulateRuleCheck,
  type SimulatedCheckResult,
} from '@/features/creator/ruleSimulator'
import { useAppLocale } from '@/lib/i18n'
import { stableRowKey } from '@/lib/stableKey'

const props = withDefaults(defineProps<{
  draft: Record<string, unknown> | null
  supportedDiceSystems: string[]
  capabilities?: RuleCapabilitiesResponse | null
  validationErrors?: string[]
}>(), {
  capabilities: null,
  validationErrors: () => [],
})

const emit = defineEmits<{
  'update-draft': [next: Record<string, unknown>]
  'commit-draft': [next: Record<string, unknown>]
}>()

const { t } = useAppLocale()
const viewTab = ref('preview')
const scrollBodyRef = ref<HTMLElement | null>(null)
const simDc = ref(12)
const simMod = ref(2)
const lastRoll = ref<SimulatedCheckResult | null>(null)
const jsonText = ref('{}')
const jsonError = ref('')

const tabs = computed(() => [
  { id: 'preview', label: t('ruleAiTabPreview'), icon: Eye },
  { id: 'edit', label: t('ruleAiTabQuickEdit'), icon: Sliders },
  { id: 'json', label: t('ruleAiTabJson'), icon: Code2 },
])

watch(viewTab, () => {
  if (scrollBodyRef.value) scrollBodyRef.value.scrollTop = 0
})

const diceSystem = computed(() => String(props.draft?.dice_system || 'd20').toLowerCase())

watch(() => props.draft, (next) => {
  jsonError.value = ''
  jsonText.value = next ? JSON.stringify(next, null, 2) : '{}'
  if (!next) {
    viewTab.value = 'preview'
    lastRoll.value = null
  }
}, { immediate: true, deep: true })

watch(diceSystem, (dice) => {
  lastRoll.value = null
  simDc.value = dice === 'd100' ? 50 : 12
  simMod.value = dice === 'd100' ? 0 : 2
}, { immediate: true })

const sampleAttrs = computed(() => (props.draft ? buildSampleAttributes(props.draft) : []))
const sampleHp = computed(() => (props.draft ? evaluateEngineHpFormula(props.draft, sampleAttrs.value) : 10))

interface AttrRow { key: string; name: string; min: number; max: number }
interface StatRow { key: string; name: string; max: number; initial?: number }

const attrRows = computed<AttrRow[]>(() => {
  const raw = props.draft?.attributes
  if (!Array.isArray(raw)) return []
  return raw.filter((x): x is Record<string, unknown> => Boolean(x && typeof x === 'object')).map(a => ({
    key: String(a.key || ''),
    name: String(a.name || a.key || ''),
    min: Number(a.min ?? 1),
    max: Number(a.max ?? 20),
  }))
})

const statRows = computed<StatRow[]>(() => {
  const raw = props.draft?.special_stats
  if (!Array.isArray(raw)) return []
  return raw.filter((x): x is Record<string, unknown> => Boolean(x && typeof x === 'object')).map(s => ({
    key: String(s.key || ''),
    name: String(s.name || s.key || ''),
    max: Number(s.max ?? 100),
    initial: s.initial !== undefined && s.initial !== '' ? Number(s.initial) : undefined,
  }))
})

const skillChips = computed<string[]>(() => {
  if (!props.draft) return []
  const list: string[] = []
  const seen = new Set<string>()
  const push = (label: unknown) => {
    const s = String(label || '').trim()
    if (s && !seen.has(s)) {
      seen.add(s)
      list.push(s)
    }
  }
  const rawSkills = props.draft.skills
  if (Array.isArray(rawSkills)) {
    for (const item of rawSkills) {
      if (typeof item === 'string') push(item)
      else if (item && typeof item === 'object') push((item as Record<string, unknown>).name || (item as Record<string, unknown>).key)
    }
  }
  const pools = props.draft.skill_pools
  if (pools && typeof pools === 'object') {
    for (const pool of Object.values(pools as Record<string, unknown>)) {
      if (Array.isArray(pool)) pool.forEach(push)
    }
  }
  return list.slice(0, 16)
})

function patchDraft(patch: Record<string, unknown>) {
  if (!props.draft) return
  emit('update-draft', { ...props.draft, ...patch })
}

function patchDiceSystem(nextDiceRaw: string) {
  if (!props.draft) return
  const nextDice = String(nextDiceRaw || 'd20').trim().toLowerCase()
  const next: Record<string, unknown> = {
    ...props.draft,
    dice_system: nextDice,
    check_mechanic: defaultCheckMechanicForDice(nextDice, props.capabilities),
  }
  if (nextDice === 'd20') {
    if (next.max_check_dc === undefined || next.max_check_dc === null) {
      next.max_check_dc = 20
    }
  } else {
    delete next.max_check_dc
  }
  emit('update-draft', next)
}

function updateAttr(index: number, patch: Partial<AttrRow>) {
  const next = attrRows.value.map((a, i) => (i === index ? { ...a, ...patch } : a))
  patchDraft({ attributes: next })
}

function nextUniqueKey(existing: ReadonlyArray<{ key: string }>, prefix: string): string {
  const used = new Set(existing.map(item => item.key.trim().toLowerCase()))
  let n = existing.length + 1
  while (used.has(`${prefix}_${n}`)) n += 1
  return `${prefix}_${n}`
}

function addAttr() {
  const key = nextUniqueKey(attrRows.value, 'attr')
  patchDraft({ attributes: [...attrRows.value, { key, name: key.toUpperCase(), min: 1, max: 20 }] })
}

function removeAttr(index: number) {
  patchDraft({ attributes: attrRows.value.filter((_, i) => i !== index) })
}

function updateStat(index: number, patch: Partial<StatRow>) {
  const next = statRows.value.map((s, i) => (i === index ? { ...s, ...patch } : s))
  patchDraft({ special_stats: next })
}

function addStat() {
  const key = nextUniqueKey(statRows.value, 'stat')
  patchDraft({ special_stats: [...statRows.value, { key, name: key.toUpperCase(), max: 100 }] })
}

function removeStat(index: number) {
  patchDraft({ special_stats: statRows.value.filter((_, i) => i !== index) })
}

function applyJson() {
  try {
    const parsed = JSON.parse(jsonText.value || '{}') as unknown
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      jsonError.value = t('invalidJsonFile')
      return
    }
    jsonError.value = ''
    emit('commit-draft', parsed as Record<string, unknown>)
  } catch {
    jsonError.value = t('invalidJsonFile')
  }
}

function verdictLabel(verdict: SimulatedCheckResult['verdict']): string {
  switch (verdict) {
    case 'crit_success': return t('ruleAiVerdictCritSuccess')
    case 'crit_failure': return t('ruleAiVerdictCritFailure')
    case 'success': return t('ruleAiVerdictSuccess')
    default: return t('ruleAiVerdictFailure')
  }
}

function runTestRoll() {
  if (!props.draft || diceSystem.value === 'none') return
  lastRoll.value = simulateRuleCheck(props.draft, Number(simMod.value) || 0, Number(simDc.value) || 10)
}
</script>

<template>
  <div class="flex flex-col h-full min-h-0" data-testid="rule-ai-draft-preview">
    <div v-if="!draft" class="flex-1 rounded-2xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/35 p-6 flex flex-col items-center justify-center text-center gap-2">
      <Dices class="h-8 w-8 text-[var(--text-muted)]/70" />
      <p class="text-sm font-semibold text-[var(--text-primary)]">{{ t('ruleAiEmptyPreviewTitle') }}</p>
      <p class="text-xs text-[var(--text-muted)] max-w-xs leading-relaxed">{{ t('ruleAiEmptyPreviewHint') }}</p>
    </div>

    <template v-else>
      <div class="shrink-0 space-y-2 pb-2.5 border-b border-[var(--border-subtle)]">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <strong class="text-sm font-bold text-[var(--text-primary)] truncate">{{ String(draft.rule_name || draft.rule_id || '') }}</strong>
            <DfBadge variant="accent">{{ diceSystem }}</DfBadge>
            <DfBadge v-if="draft.gm_title" variant="neutral">{{ String(draft.gm_title) }}</DfBadge>
          </div>
          <DfTabs v-model="viewTab" :items="tabs" size="xs" class="shrink-0" data-testid="rule-ai-preview-tabs" />
        </div>
        <p class="text-[11.5px] text-[var(--text-muted)] line-clamp-2">{{ String(draft.description || t('noDescription')) }}</p>
      </div>

      <div ref="scrollBodyRef" class="flex-1 min-h-0 overflow-y-auto pt-3 pr-1 space-y-3 text-xs">
        <DfAlert v-if="validationErrors.length" variant="danger" data-testid="rule-ai-validation-errors">
          <div class="space-y-1">
            <strong class="block text-[11.5px]">{{ t('ruleAiValTitle') }}</strong>
            <ul class="list-disc pl-4 space-y-0.5 text-[11px]">
              <li v-for="(err, idx) in validationErrors" :key="`${idx}-${err}`">{{ err }}</li>
            </ul>
          </div>
        </DfAlert>

        <!-- Preview & Live Dice Simulator -->
        <template v-if="viewTab === 'preview'">
          <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
            <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5">
              <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('creatorRuleHpFormula') }}</div>
              <div class="mt-0.5 font-mono font-semibold text-[var(--text-primary)] truncate">{{ String(draft.hp_formula || '10 + con * 2') }}</div>
              <div class="text-[10.5px] text-[var(--accent-strong)] mt-0.5">{{ t('ruleAiSampleHp', { hp: sampleHp }) }}</div>
            </div>
            <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5">
              <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('ruleFieldCurrency') }}</div>
              <div class="mt-0.5 font-semibold text-[var(--text-primary)] truncate">{{ String(draft.currency || (draft.currency_system as Record<string, unknown> | undefined)?.name || '—') }}</div>
            </div>
            <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5 col-span-2 sm:col-span-1">
              <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('creatorRulePointPool') }}</div>
              <div class="mt-0.5 font-mono font-semibold text-[var(--text-primary)]">{{ Number(draft.attribute_points ?? 60) }}</div>
            </div>
          </div>

          <section v-if="sampleAttrs.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-2">
            <strong class="text-[11.5px] text-[var(--text-primary)]">{{ t('attributes') }} ({{ sampleAttrs.length }})</strong>
            <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
              <div v-for="a in sampleAttrs" :key="a.key" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 px-2.5 py-1.5 flex items-center justify-between gap-2">
                <div class="min-w-0">
                  <div class="font-medium text-[var(--text-primary)] truncate">{{ a.name }}</div>
                  <div class="font-mono text-[10px] text-[var(--text-muted)]">{{ a.key }}</div>
                </div>
                <div class="text-right font-mono shrink-0">
                  <div class="font-bold text-[var(--accent-strong)]">{{ a.value }}</div>
                  <div v-if="diceSystem === 'd20'" class="text-[10px] text-[var(--text-muted)]">{{ a.modifier >= 0 ? `+${a.modifier}` : a.modifier }}</div>
                </div>
              </div>
            </div>
          </section>

          <section v-if="statRows.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-2">
            <strong class="text-[11.5px] text-[var(--text-primary)]">{{ t('ruleSpecialStatsTitle') }} ({{ statRows.length }})</strong>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <div v-for="s in statRows" :key="s.key" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 px-2.5 py-1.5 flex items-center justify-between gap-2">
                <span class="font-medium text-[var(--text-primary)] truncate">{{ s.name }}</span>
                <span class="font-mono text-[11px] text-[var(--accent-strong)] shrink-0">{{ s.initial ?? s.max }} / {{ s.max }}</span>
              </div>
            </div>
          </section>

          <section v-if="skillChips.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-1.5">
            <strong class="text-[11.5px] text-[var(--text-primary)]">{{ t('creatorRuleSkills') }} ({{ skillChips.length }})</strong>
            <div class="flex flex-wrap gap-1.5">
              <DfBadge v-for="sk in skillChips" :key="sk" variant="neutral">{{ sk }}</DfBadge>
            </div>
          </section>

          <!-- Built-in Check Simulator -->
          <section v-if="diceSystem !== 'none'" class="rounded-xl border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/25 p-3 space-y-2.5" data-testid="rule-ai-simulator">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-[11.5px] text-[var(--accent-strong)] inline-flex items-center gap-1.5">
                <Dices class="h-3.5 w-3.5" /><span>{{ t('ruleAiSimulatorTitle') }}</span>
              </strong>
              <DfButton size="xs" variant="accent-soft" data-testid="rule-ai-sim-roll" @click="runTestRoll">
                <Dices class="h-3.5 w-3.5" /><span>{{ t('ruleAiSimulatorRoll') }}</span>
              </DfButton>
            </div>
            <div class="grid grid-cols-2 gap-2">
              <label class="space-y-1">
                <span class="text-[10.5px] text-[var(--text-muted)]">{{ diceSystem === 'd100' ? t('ruleAiSimTargetPercent') : t('ruleAiSimTargetDc') }}</span>
                <DfInput v-model.number="simDc" type="number" min="1" max="100" />
              </label>
              <label class="space-y-1">
                <span class="text-[10.5px] text-[var(--text-muted)]">{{ t('ruleAiSimModifier') }}</span>
                <DfInput v-model.number="simMod" type="number" :disabled="diceSystem === 'd100'" />
              </label>
            </div>
            <div v-if="lastRoll" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 px-3 py-2 flex items-center justify-between gap-2 font-mono text-[11.5px]" data-testid="rule-ai-sim-result">
              <span>{{ lastRoll.diceExpr }} → <strong>{{ lastRoll.naturalRoll }}</strong><template v-if="diceSystem !== 'd100'"> + {{ lastRoll.modifier }} = <strong>{{ lastRoll.total }}</strong></template> / {{ lastRoll.targetDc }}</span>
              <DfBadge :variant="lastRoll.verdict === 'crit_success' || lastRoll.verdict === 'success' ? 'success' : 'danger'">
                {{ verdictLabel(lastRoll.verdict) }}
              </DfBadge>
            </div>
          </section>

          <section v-if="draft.gm_prompt_appendix" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-1">
            <strong class="text-[11.5px] text-[var(--text-primary)]">{{ t('ruleFieldSystemPrompt') }}</strong>
            <p class="text-[11.5px] text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed">{{ String(draft.gm_prompt_appendix) }}</p>
          </section>
        </template>

        <!-- Quick Manual Edit (feeds right back into next AI turn) -->
        <template v-else-if="viewTab === 'edit'">
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <DfField :label="t('ruleSystem')">
              <DfInput :model-value="String(draft.rule_name || '')" @update:model-value="patchDraft({ rule_name: String($event) })" />
            </DfField>
            <DfField :label="t('ruleFieldHostTitle')">
              <DfInput :model-value="String(draft.gm_title || 'GM')" @update:model-value="patchDraft({ gm_title: String($event) })" />
            </DfField>
            <DfField :label="t('ruleFieldDiceMechanic')">
              <DfSelect
                :model-value="diceSystem"
                size="md"
                :aria-label="t('ruleFieldDiceMechanic')"
                data-testid="rule-ai-edit-dice"
                @update:model-value="patchDiceSystem(String($event))"
              >
                <option v-for="ds in supportedDiceSystems" :key="ds" :value="ds">{{ ds }}</option>
              </DfSelect>
            </DfField>
            <DfField :label="t('creatorRuleHpFormula')">
              <DfInput :model-value="String(draft.hp_formula || '')" @update:model-value="patchDraft({ hp_formula: String($event) })" />
            </DfField>
            <DfField :label="t('ruleFieldCurrency')">
              <DfInput :model-value="String(draft.currency || '')" @update:model-value="patchDraft({ currency: String($event) })" />
            </DfField>
            <DfField :label="t('creatorRulePointPool')">
              <DfInput :model-value="Number(draft.attribute_points ?? 60)" type="number" min="0" @update:model-value="patchDraft({ attribute_points: Number($event) })" />
            </DfField>
            <DfField v-if="diceSystem === 'd20'" :label="t('creatorRuleMaxDc')">
              <DfInput
                :model-value="Number(draft.max_check_dc ?? 20)"
                type="number"
                :min="capabilities?.max_check_dc_range?.[0] ?? 1"
                :max="capabilities?.max_check_dc_range?.[1] ?? 40"
                data-testid="rule-ai-edit-max-dc"
                @update:model-value="patchDraft({ max_check_dc: Number($event) })"
              />
            </DfField>
          </div>
          <DfField :label="t('description')">
            <DfTextarea :model-value="String(draft.description || '')" rows="2" class="p-2 text-xs" @update:model-value="patchDraft({ description: String($event) })" />
          </DfField>

          <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-2.5 space-y-2">
            <div class="flex items-center justify-between">
              <strong>{{ t('attributes') }} ({{ attrRows.length }})</strong>
              <DfButton size="xs" variant="outline" @click="addAttr"><Plus class="h-3 w-3" /><span>{{ t('add') }}</span></DfButton>
            </div>
            <div v-for="(a, idx) in attrRows" :key="stableRowKey(a, 'ai-attr')" class="grid grid-cols-[1fr_1fr_60px_60px_28px] gap-1.5 items-center">
              <DfInput :model-value="a.key" placeholder="STR" @update:model-value="updateAttr(idx, { key: String($event) })" />
              <DfInput :model-value="a.name" :placeholder="t('creatorSchemaFieldName')" @update:model-value="updateAttr(idx, { name: String($event) })" />
              <DfInput :model-value="a.min" type="number" @update:model-value="updateAttr(idx, { min: Number($event) })" />
              <DfInput :model-value="a.max" type="number" @update:model-value="updateAttr(idx, { max: Number($event) })" />
              <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" :aria-label="t('ruleRemoveAttribute')" @click="removeAttr(idx)">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </section>

          <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-2.5 space-y-2">
            <div class="flex items-center justify-between">
              <strong>{{ t('ruleSpecialStatsTitle') }} ({{ statRows.length }})</strong>
              <DfButton size="xs" variant="outline" @click="addStat"><Plus class="h-3 w-3" /><span>{{ t('add') }}</span></DfButton>
            </div>
            <div v-for="(s, idx) in statRows" :key="stableRowKey(s, 'ai-stat')" class="grid grid-cols-[1fr_1fr_68px_28px] gap-1.5 items-center">
              <DfInput :model-value="s.key" placeholder="qi" @update:model-value="updateStat(idx, { key: String($event) })" />
              <DfInput :model-value="s.name" :placeholder="t('creatorSchemaFieldName')" @update:model-value="updateStat(idx, { name: String($event) })" />
              <DfInput :model-value="s.max" type="number" @update:model-value="updateStat(idx, { max: Number($event) })" />
              <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" :aria-label="t('ruleRemoveResource')" @click="removeStat(idx)">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </section>

          <DfField :label="t('ruleFieldSystemPrompt')">
            <DfTextarea :model-value="String(draft.gm_prompt_appendix || '')" rows="3" class="p-2 text-xs" @update:model-value="patchDraft({ gm_prompt_appendix: String($event) })" />
          </DfField>
        </template>

        <!-- Raw JSON Tab -->
        <template v-else>
          <p v-if="jsonError" class="text-[var(--danger)] text-xs">{{ jsonError }}</p>
          <DfTextarea v-model="jsonText" rows="15" class="p-2.5 font-mono text-[11.5px]" :aria-label="t('ruleAiTabJson')" />
          <div class="flex justify-end">
            <DfButton size="xs" variant="outline" @click="applyJson">{{ t('ruleAiApplyJson') }}</DfButton>
          </div>
        </template>
      </div>
    </template>
  </div>
</template>
