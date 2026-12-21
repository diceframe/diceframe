<script setup lang="ts">
import { ref, watch } from 'vue'
import { Code2, LayoutGrid, Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { RuleSummary } from '@/api/types'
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
const diceMechanic = ref('1d20')
const currencyName = ref('')
const systemPrompt = ref('')
const attrs = ref<AttrRow[]>([])
const resources = ref<ResourceRow[]>([])
const rawJson = ref('{}')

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

function buildPayload(): Record<string, unknown> {
  const baseRuleId = sourceRuleId.value || props.allRules[0]?.rule_id || ''
  return {
    ...(!id.value ? { rule_id: `custom_rule_${Date.now().toString(36)}`, source_rule_id: baseRuleId } : {}),
    rule_name: name.value.trim(),
    name: name.value.trim(),
    display_name: name.value.trim(),
    description: description.value.trim(),
    gm_title: gmTitle.value.trim() || 'GM',
    dice_mechanic: diceMechanic.value.trim(),
    currency_name: currencyName.value.trim(),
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
    system_prompt: systemPrompt.value.trim(),
  }
}

watch(() => [props.open, props.rule] as const, ([isOpen, r]) => {
  if (!isOpen) return
  jsonMode.value = false
  const rec = (r || {}) as Record<string, unknown>
  id.value = r?.rule_id
  sourceRuleId.value = String(rec.source_rule_id || r?.rule_id || props.allRules[0]?.rule_id || '')
  name.value = r ? resolveRuleTitle(r, locale.value) : ''
  description.value = r ? resolveRuleDescription(r, locale.value) : ''
  gmTitle.value = String(r?.gm_title || 'GM')
  diceMechanic.value = String(r?.dice || r?.mechanics || rec.dice_mechanic || '1d20')
  currencyName.value = String(r?.currency_name || rec.currency_name || t('currencyGold'))
  systemPrompt.value = String(rec.system_prompt || '')
  attrs.value = parseAttrs(rec.attributes)
  resources.value = parseResources(rec.special_stats)
  rawJson.value = JSON.stringify(r || {}, null, 2)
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
      if (parsed.dice_mechanic !== undefined) diceMechanic.value = String(parsed.dice_mechanic || '')
      if (parsed.currency_name !== undefined) currencyName.value = String(parsed.currency_name || '')
      if (Array.isArray(parsed.attributes)) attrs.value = parseAttrs(parsed.attributes)
      if (Array.isArray(parsed.special_stats)) resources.value = parseResources(parsed.special_stats)
      if (parsed.system_prompt !== undefined) systemPrompt.value = String(parsed.system_prompt || '')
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
    toast.success(t('settingsSaved'))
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
          <label class="space-y-1"><span class="text-[var(--text-secondary)] font-medium">{{ t('ruleSystem') }}</span><DfInput v-model="name" /></label>
          <label class="space-y-1"><span class="text-[var(--text-secondary)] font-medium">{{ t('ruleFieldHostTitle') }}</span><DfInput v-model="gmTitle" /></label>
          <label class="space-y-1"><span class="text-[var(--text-secondary)] font-medium">{{ t('ruleFieldDiceMechanic') }}</span><DfInput v-model="diceMechanic" /></label>
          <label class="space-y-1"><span class="text-[var(--text-secondary)] font-medium">{{ t('ruleFieldCurrency') }}</span><DfInput v-model="currencyName" /></label>
        </div>

        <label class="block space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('description') }}</span>
          <textarea v-model="description" rows="2" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" />
        </label>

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
              <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="attrs.splice(idx, 1)">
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
              <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="resources.splice(idx, 1)">
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </section>

        <label class="block space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('ruleFieldSystemPrompt') }}</span>
          <textarea v-model="systemPrompt" rows="4" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 outline-none" />
        </label>
      </template>

      <textarea v-else v-model="rawJson" rows="14" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono outline-none" />
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="saving" @click="save">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>
