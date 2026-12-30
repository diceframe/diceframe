<script setup lang="ts">
import { ref, watch } from 'vue'
import { Code2, LayoutGrid, Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { RuleCapabilitiesResponse } from '@/api/modules/catalog'
import type { RuleSummary } from '@/api/types'
import { defaultCheckMechanicForDice } from '@/features/creator/ruleSimulator'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleDescription, resolveRuleTitle } from '@/lib/ruleDisplay'
import { stableRowKey } from '@/lib/stableKey'
import { useToastStore } from '@/stores/useToastStore'

interface AttrRow {
  key: string
  name: string
  min: number
  max: number
}

interface ResourceRow {
  key: string
  name: string
  max: number
  initial?: number
}

const props = defineProps<{
  open: boolean
  rule: RuleSummary | null
  allRules: RuleSummary[]
}>()

const emit = defineEmits<{
  close: []
  saved: []
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const jsonMode = ref(false)
const saving = ref(false)
const id = ref<string | undefined>(undefined)
const sourceRuleId = ref('')
const name = ref('')
const description = ref('')
const gmTitle = ref('GM')
const diceMechanic = ref('d20')
const ruleCapabilities = ref<RuleCapabilitiesResponse | null>(null)
const supportedDiceSystems = ref<string[]>(['d20', 'd100', 'none'])
const hpFormula = ref('10 + con * 2')
const currencyName = ref('')
const systemPrompt = ref('')
const attrs = ref<AttrRow[]>([])
const resources = ref<ResourceRow[]>([])
const rawJson = ref('{}')
const loadedTemplate = ref<Record<string, unknown> | null>(null)

function parseAttrs(raw: unknown): AttrRow[] {
  if (!Array.isArray(raw) || !raw.length) {
    return ['STR', 'DEX', 'CON', 'INT', 'WIS', 'CHA'].map(k => ({ key: k, name: k, min: 1, max: 20 }))
  }
  return raw.map((item) => {
    if (typeof item === 'string') return { key: item, name: item, min: 1, max: 20 }
    const rec = (item || {}) as Record<string, unknown>
    const k = String(rec.key || rec.id || rec.name || '')
    return {
      key: k,
      name: String(rec.name || k),
      min: Number(rec.min ?? 1),
      max: Number(rec.max ?? 20),
    }
  }).filter(a => a.key)
}

function parseResources(raw: unknown): ResourceRow[] {
  if (!Array.isArray(raw)) return []
  return raw
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map(rec => ({
      key: String(rec.key || ''),
      name: String(rec.name || ''),
      max: Number(rec.max ?? 100),
      initial: rec.initial !== undefined && rec.initial !== '' ? Number(rec.initial) : undefined,
    }))
}

function normalizeDiceSystem(raw: string): string {
  const s = raw.trim().toLowerCase()
  if (supportedDiceSystems.value.includes(s)) return s
  if (s.includes('d100') || s === 'percentile') return 'd100'
  if (s === 'none' || s === 'freeform') return 'none'
  return 'd20'
}

function buildPayload(): Record<string, unknown> {
  const baseRuleId = sourceRuleId.value || props.allRules[0]?.rule_id || ''
  const base = id.value && loadedTemplate.value ? { ...loadedTemplate.value } : {}
  const existingCurrency = base.currency_system && typeof base.currency_system === 'object'
    ? { ...(base.currency_system as Record<string, unknown>) }
    : undefined
  const currName = currencyName.value.trim()
  const currencySystem = currName
    ? (existingCurrency ? { ...existingCurrency, name: currName } : { enabled: true, name: currName, symbol: currName })
    : existingCurrency
  const promptText = systemPrompt.value.trim()
  const normalizedDice = normalizeDiceSystem(diceMechanic.value)
  const existingCheck = base.check_mechanic && typeof base.check_mechanic === 'object'
    ? (base.check_mechanic as Record<string, unknown>)
    : null
  const existingCheckDice = existingCheck ? String(existingCheck.dice || '').trim().toLowerCase() : ''
  const nextCheckMechanic = existingCheck && existingCheckDice === normalizedDice
    ? existingCheck
    : defaultCheckMechanicForDice(normalizedDice, ruleCapabilities.value)
  const nextPayload: Record<string, unknown> = {
    ...base,
    ...(!id.value ? { rule_id: `custom_rule_${Date.now().toString(36)}`, source_rule_id: baseRuleId } : {}),
    rule_name: name.value.trim(),
    name: name.value.trim(),
    display_name: name.value.trim(),
    description: description.value.trim(),
    gm_title: gmTitle.value.trim() || 'GM',
    dice_system: normalizedDice,
    check_mechanic: nextCheckMechanic,
    hp_formula: hpFormula.value.trim() || '10 + con * 2',
    ...(currName ? { currency: currName } : {}),
    ...(currencySystem ? { currency_system: currencySystem } : {}),
    attributes: attrs.value
      .filter(a => a.key.trim())
      .map(a => ({ key: a.key.trim(), name: a.name.trim() || a.key.trim(), min: Number(a.min) || 1, max: Number(a.max) || 20 })),
    special_stats: resources.value
      .filter(r => r.key.trim())
      .map(r => ({
        key: r.key.trim(),
        name: r.name.trim() || r.key.trim(),
        max: Number(r.max) || 100,
        ...(r.initial !== undefined ? { initial: Number(r.initial) } : {}),
      })),
    gm_prompt_appendix: promptText,
    system_prompt: promptText,
  }
  if (normalizedDice !== 'd20') {
    delete nextPayload.max_check_dc
  } else if (nextPayload.max_check_dc === undefined || nextPayload.max_check_dc === null) {
    nextPayload.max_check_dc = 20
  }
  return nextPayload
}

watch(() => [props.open, props.rule] as const, async ([isOpen, r]) => {
  if (!isOpen) return
  jsonMode.value = false
  loadedTemplate.value = null
  catalogApi.ruleCapabilities().then((caps) => {
    ruleCapabilities.value = caps
    if (Array.isArray(caps.supported_dice_system_ids) && caps.supported_dice_system_ids.length) {
      supportedDiceSystems.value = caps.supported_dice_system_ids
    }
  }).catch(() => { /* keep defaults */ })
  const rec = (r || {}) as Record<string, unknown>
  id.value = r?.rule_id
  sourceRuleId.value = String(rec.source_rule_id || r?.rule_id || props.allRules[0]?.rule_id || '')
  name.value = r ? resolveRuleTitle(r, locale.value) : ''
  description.value = r ? resolveRuleDescription(r, locale.value) : ''
  gmTitle.value = String(r?.gm_title || 'GM')
  diceMechanic.value = normalizeDiceSystem(String(rec.dice_system || r?.dice || r?.mechanics || 'd20'))
  hpFormula.value = String(rec.hp_formula || '10 + con * 2')
  const currSys = rec.currency_system as Record<string, unknown> | undefined
  currencyName.value = String(currSys?.name || r?.currency_name || rec.currency_name || rec.currency || t('currencyGold'))
  systemPrompt.value = String(rec.gm_prompt_appendix || rec.system_prompt || '')
  attrs.value = parseAttrs(rec.attributes)
  resources.value = parseResources(rec.special_stats)
  rawJson.value = JSON.stringify(r || {}, null, 2)
  if (r?.rule_id) {
    try {
      const detail = await catalogApi.ruleDetail(r.rule_id, locale.value)
      const full = detail.rule
      if (full && typeof full === 'object') {
        loadedTemplate.value = full
        if (full.rule_name) name.value = String(full.rule_name)
        if (full.description !== undefined) description.value = String(full.description || '')
        if (full.gm_title) gmTitle.value = String(full.gm_title)
        if (full.dice_system) diceMechanic.value = normalizeDiceSystem(String(full.dice_system))
        if (full.hp_formula) hpFormula.value = String(full.hp_formula)
        const cs = full.currency_system as Record<string, unknown> | undefined
        if (cs?.name || full.currency) currencyName.value = String(cs?.name || full.currency)
        if (full.gm_prompt_appendix !== undefined || full.system_prompt !== undefined) {
          systemPrompt.value = String(full.gm_prompt_appendix || full.system_prompt || '')
        }
        if (Array.isArray(full.attributes)) attrs.value = parseAttrs(full.attributes)
        if (Array.isArray(full.special_stats)) resources.value = parseResources(full.special_stats)
        rawJson.value = JSON.stringify(full, null, 2)
      }
    } catch { /* keep summary fields */ }
  }
}, { immediate: true })

function toggleMode() {
  if (!jsonMode.value) {
    rawJson.value = JSON.stringify(buildPayload(), null, 2)
  } else {
    try {
      const parsed = JSON.parse(rawJson.value || '{}') as Record<string, unknown>
      if (parsed.name || parsed.rule_name) name.value = String(parsed.name || parsed.rule_name)
      if (parsed.description !== undefined) description.value = String(parsed.description || '')
      if (parsed.gm_title !== undefined) gmTitle.value = String(parsed.gm_title || 'GM')
      if (parsed.dice_system !== undefined || parsed.dice_mechanic !== undefined) diceMechanic.value = normalizeDiceSystem(String(parsed.dice_system || parsed.dice_mechanic || ''))
      if (parsed.hp_formula !== undefined) hpFormula.value = String(parsed.hp_formula || '10 + con * 2')
      const cs = parsed.currency_system as Record<string, unknown> | undefined
      if (cs?.name !== undefined || parsed.currency_name !== undefined || parsed.currency !== undefined) currencyName.value = String(cs?.name || parsed.currency_name || parsed.currency || '')
      if (Array.isArray(parsed.attributes)) attrs.value = parseAttrs(parsed.attributes)
      if (Array.isArray(parsed.special_stats)) resources.value = parseResources(parsed.special_stats)
      if (parsed.gm_prompt_appendix !== undefined || parsed.system_prompt !== undefined) systemPrompt.value = String(parsed.gm_prompt_appendix || parsed.system_prompt || '')
    } catch { /* keep form state */ }
  }
  jsonMode.value = !jsonMode.value
}

async function save() {
  if (!name.value.trim() && !jsonMode.value) return
  saving.value = true
  try {
    const payload = jsonMode.value
      ? (JSON.parse(rawJson.value || '{}') as Record<string, unknown>)
      : buildPayload()
    if (id.value) await catalogApi.updateRule(id.value, payload)
    else await catalogApi.createRule(payload)
    toast.success(t('saved'))
    emit('saved')
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <DfModal :open="open" :title="t('createCustomRule')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-4 text-xs max-h-[70vh] overflow-y-auto pr-1">
      <div class="flex justify-end">
        <button
          type="button"
          class="inline-flex items-center gap-1 text-[11.5px] text-[var(--accent-strong)] hover:underline cursor-pointer"
          @click="toggleMode"
        >
          <LayoutGrid v-if="jsonMode" class="h-3.5 w-3.5" />
          <Code2 v-else class="h-3.5 w-3.5" />
          <span>{{ jsonMode ? t('ruleVisualForm') : t('ruleJsonSync') }}</span>
        </button>
      </div>

      <template v-if="!jsonMode">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <DfField for-id="rule-visual-name" :label="t('ruleSystem')" class="space-y-1">
            <template #default="{ id }">
              <DfInput :id="id" v-model="name" />
            </template>
          </DfField>
          <DfField for-id="rule-visual-gm-title" :label="t('ruleFieldHostTitle')" class="space-y-1">
            <template #default="{ id }">
              <DfInput :id="id" v-model="gmTitle" />
            </template>
          </DfField>
          <DfField for-id="rule-visual-dice-mechanic" :label="t('ruleFieldDiceMechanic')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect :id="id" v-model="diceMechanic" size="md" :aria-label="t('ruleFieldDiceMechanic')">
                <option v-for="ds in supportedDiceSystems" :key="ds" :value="ds">{{ ds }}</option>
              </DfSelect>
            </template>
          </DfField>
          <DfField for-id="rule-visual-currency" :label="t('ruleFieldCurrency')" class="space-y-1">
            <template #default="{ id }">
              <DfInput :id="id" v-model="currencyName" />
            </template>
          </DfField>
          <DfField for-id="rule-visual-hp-formula" :label="t('creatorRuleHpFormula')" class="space-y-1 sm:col-span-2">
            <template #default="{ id }">
              <DfInput :id="id" v-model="hpFormula" placeholder="10 + con * 2" />
            </template>
          </DfField>
        </div>

        <DfField for-id="rule-visual-description" :label="t('description')" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="description" rows="2" class="p-2.5 text-xs" />
          </template>
        </DfField>

        <!-- Visual Attributes List -->
        <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-2">
          <div class="flex items-center justify-between">
            <strong class="text-[var(--text-primary)]">{{ t('attributes') }} ({{ attrs.length }})</strong>
            <DfButton size="xs" variant="outline" @click="attrs.push({ key: '', name: '', min: 1, max: 20 })">
              <Plus class="h-3 w-3" /><span>{{ t('add') }}</span>
            </DfButton>
          </div>
          <div class="space-y-1.5">
            <div v-for="(attr, idx) in attrs" :key="stableRowKey(attr, 'attr')" class="grid grid-cols-[1fr_1fr_68px_68px_32px] gap-1.5 items-center">
              <DfInput v-model="attr.key" placeholder="STR" />
              <DfInput v-model="attr.name" :placeholder="t('worldName')" />
              <DfInput v-model.number="attr.min" type="number" />
              <DfInput v-model.number="attr.max" type="number" />
              <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="attrs.splice(idx, 1)" :aria-label="t('ruleRemoveAttribute')">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </section>

        <!-- Visual Special Resources (MP / SAN / Qi) -->
        <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-2">
          <div class="flex items-center justify-between">
            <strong class="text-[var(--text-primary)]">{{ t('ruleSpecialStatsTitle') }} ({{ resources.length }})</strong>
            <DfButton size="xs" variant="outline" @click="resources.push({ key: '', name: '', max: 100 })">
              <Plus class="h-3 w-3" /><span>{{ t('add') }}</span>
            </DfButton>
          </div>
          <p class="text-[11px] text-[var(--text-muted)]">{{ t('ruleSpecialStatsHint') }}</p>
          <div v-if="resources.length" class="space-y-1.5">
            <div v-for="(res, idx) in resources" :key="stableRowKey(res, 'res')" class="grid grid-cols-[1fr_1fr_76px_76px_32px] gap-1.5 items-center">
              <DfInput v-model="res.key" placeholder="mp / san" />
              <DfInput v-model="res.name" :placeholder="t('worldName')" />
              <DfInput v-model.number="res.max" type="number" placeholder="100" />
              <DfInput :model-value="res.initial ?? ''" type="number" :placeholder="t('optional')" @update:model-value="res.initial = String($event).trim() ? Number($event) : undefined" />
              <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="resources.splice(idx, 1)" :aria-label="t('ruleRemoveResource')">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </section>

        <DfField for-id="rule-visual-system-prompt" :label="t('ruleFieldSystemPrompt')" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="systemPrompt" rows="4" class="p-2.5 text-xs" />
          </template>
        </DfField>
      </template>

      <DfTextarea v-else v-model="rawJson" rows="14" :aria-label="t('ruleJsonSync')" class="p-3 font-mono text-xs" />
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="saving" @click="save">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>
