<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Code2, Dices, LayoutGrid, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import CreatorSchemaForm from './CreatorSchemaForm.vue'
import type { SchemaDescriptor } from '@/features/creator/schemaEngine'
import {
  buildSampleAttributes,
  evaluateSampleHp,
  simulateRuleCheck,
  type SimulatedCheckResult,
} from '@/features/creator/ruleSimulator'
import { useAppLocale } from '@/lib/i18n'

const emit = defineEmits<{
  'ask-ai': [prompt: string]
}>()

const content = defineModel<string>({ required: true })
const { t } = useAppLocale()

const mode = ref<'visual' | 'source'>('visual')
const doc = ref<Record<string, unknown>>({})
const parseError = ref('')
const simDc = ref(12)
const simMod = ref(2)
const lastRoll = ref<SimulatedCheckResult | null>(null)
let lastCommitted = ''

function syncFromContent(raw: string) {
  parseError.value = ''
  try {
    const parsed = JSON.parse(raw || '{}') as unknown
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      doc.value = parsed as Record<string, unknown>
    } else {
      parseError.value = t('invalidJsonFile')
    }
  } catch {
    parseError.value = t('invalidJsonFile')
  }
}

watch(content, (next) => {
  if (next === lastCommitted) return
  syncFromContent(next)
}, { immediate: true })

function commit(next: Record<string, unknown>) {
  doc.value = next
  const serialized = `${JSON.stringify(next, null, 2)}\n`
  lastCommitted = serialized
  content.value = serialized
}

const ruleDescriptor = computed<SchemaDescriptor>(() => ({
  fields: [
    { path: 'rule_name', label: t('creatorSchemaFieldName'), type: 'text' },
    { path: 'dice_system', label: t('creatorRuleDiceSystem'), type: 'text', placeholder: 'd20 / d100 / 2d6' },
    { path: 'attribute_points', label: t('creatorRulePointPool'), type: 'number', min: 0 },
    { path: 'hp_formula', label: t('creatorRuleHpFormula'), type: 'text', placeholder: '10 + CON' },
    { path: 'combat_model', label: t('creatorRuleCombatModel'), type: 'text', placeholder: 'hp_based' },
    { path: 'max_check_dc', label: t('creatorRuleMaxDc'), type: 'number' },
    { path: 'check_mechanic.dice', label: t('creatorRuleCheckDice'), type: 'text', placeholder: 'd20' },
    { path: 'check_mechanic.comparison', label: t('creatorRuleComparison'), type: 'text', placeholder: 'roll_plus_modifier_gte_target' },
    { path: 'check_mechanic.critical.success', label: t('creatorRuleCritSuccess'), type: 'number' },
    { path: 'check_mechanic.critical.failure', label: t('creatorRuleCritFailure'), type: 'number' },
    { path: 'description', label: t('description'), type: 'textarea' },
  ],
  lists: [
    {
      path: 'attributes',
      label: t('creatorRuleAttributes'),
      keyOf: (item, idx) => String(item.key ?? idx),
      blank: () => ({ key: '', name: '', description: '', min: 1, max: 20 }),
      fields: [
        { path: 'key', label: t('creatorSchemaFieldKey'), type: 'text' },
        { path: 'name', label: t('creatorSchemaFieldName'), type: 'text' },
        { path: 'description', label: t('description'), type: 'textarea' },
        { path: 'min', label: t('creatorSchemaFieldMin'), type: 'number' },
        { path: 'max', label: t('creatorSchemaFieldMax'), type: 'number' },
      ],
    },
    {
      path: 'skills',
      label: t('creatorRuleSkills'),
      keyOf: (item, idx) => String(item.key ?? idx),
      blank: () => ({ key: '', name: '' }),
      fields: [
        { path: 'key', label: t('creatorSchemaFieldKey'), type: 'text' },
        { path: 'name', label: t('creatorSchemaFieldName'), type: 'text' },
      ],
    },
  ],
}))

const sampleAttrs = computed(() => buildSampleAttributes(doc.value))
const sampleHp = computed(() => evaluateSampleHp(doc.value, sampleAttrs.value))

function runTestRoll() {
  lastRoll.value = simulateRuleCheck(doc.value, Number(simMod.value) || 0, Number(simDc.value) || 10)
}
</script>

<template>
  <div class="df-rule-designer space-y-3 text-xs" data-testid="creator-rule-designer">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 gap-0.5">
        <button
          type="button"
          class="h-7 px-2.5 rounded-md inline-flex items-center gap-1 cursor-pointer"
          :class="mode === 'visual' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="mode = 'visual'"
        >
          <LayoutGrid class="h-3.5 w-3.5" />
          <span>{{ t('creatorVisualMode') }}</span>
        </button>
        <button
          type="button"
          class="h-7 px-2.5 rounded-md inline-flex items-center gap-1 cursor-pointer"
          :class="mode === 'source' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="mode = 'source'"
        >
          <Code2 class="h-3.5 w-3.5" />
          <span>{{ t('creatorSourceMode') }}</span>
        </button>
      </div>
      <DfButton size="xs" variant="outline" @click="emit('ask-ai', t('creatorAiPromptRuleChecks'))">
        <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('creatorAskAiBalanceRule') }}</span>
      </DfButton>
    </div>

    <div v-if="parseError" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger-soft)]/50 p-3 text-[var(--danger)]">
      {{ parseError }}
    </div>

    <textarea
      v-else-if="mode === 'source'"
      v-model="content"
      rows="20"
      class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/80 p-3.5 font-mono text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
    />

    <div v-else class="df-rule-designer-grid grid gap-4 items-start">
      <div class="min-w-0">
        <CreatorSchemaForm :model-value="doc" :descriptor="ruleDescriptor" @update:model-value="commit($event)" />
      </div>

      <!-- Live Rule & Character Preview Simulator -->
      <aside class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-3 min-w-0">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
            <Dices class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('creatorRuleSimTitle') }}</span>
          </div>
          <span class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] font-mono text-[10.5px] text-[var(--text-muted)]">
            HP {{ sampleHp }}
          </span>
        </div>

        <div v-if="sampleAttrs.length" class="grid grid-cols-3 gap-1.5">
          <div
            v-for="a in sampleAttrs"
            :key="a.key"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 text-center"
          >
            <div class="text-[10px] text-[var(--text-muted)] truncate">{{ a.name }}</div>
            <div class="df-display text-sm font-bold text-[var(--text-primary)]">{{ a.value }}</div>
            <div class="text-[10px] font-mono text-[var(--accent-strong)]">
              {{ a.modifier >= 0 ? `+${a.modifier}` : a.modifier }}
            </div>
          </div>
        </div>
        <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('creatorRuleSimNoAttrs') }}</p>

        <div class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
          <div class="grid grid-cols-2 gap-2">
            <label class="space-y-1">
              <span class="text-[10.5px] text-[var(--text-muted)]">{{ t('creatorRuleSimMod') }}</span>
              <DfInput type="number" :model-value="String(simMod)" @update:model-value="simMod = Number($event) || 0" />
            </label>
            <label class="space-y-1">
              <span class="text-[10.5px] text-[var(--text-muted)]">{{ t('creatorRuleSimDc') }}</span>
              <DfInput type="number" :model-value="String(simDc)" @update:model-value="simDc = Number($event) || 10" />
            </label>
          </div>
          <DfButton size="sm" variant="primary" class="w-full" @click="runTestRoll">
            <Dices class="h-3.5 w-3.5" />
            <span>{{ t('creatorRuleSimRollBtn') }}</span>
          </DfButton>

          <div
            v-if="lastRoll"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-1 text-center"
          >
            <div class="text-[11px] font-mono text-[var(--text-muted)]">
              {{ lastRoll.diceExpr }} ({{ lastRoll.naturalRoll }})
              <span v-if="lastRoll.modifier !== 0"> {{ lastRoll.modifier > 0 ? `+ ${lastRoll.modifier}` : `- ${Math.abs(lastRoll.modifier)}` }}</span>
              = <strong class="text-[var(--text-primary)]">{{ lastRoll.total }}</strong> / DC {{ lastRoll.targetDc }}
            </div>
            <div
              class="font-bold text-xs"
              :class="lastRoll.verdict === 'crit_success' || lastRoll.verdict === 'success' ? 'text-[var(--success)]' : 'text-[var(--danger)]'"
            >
              {{ t(`creatorRuleSimVerdict_${lastRoll.verdict}`) }}
            </div>
          </div>
        </div>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.df-rule-designer {
  container-type: inline-size;
}
.df-rule-designer-grid {
  grid-template-columns: minmax(0, 1fr);
}
@container (min-width: 780px) {
  .df-rule-designer-grid {
    grid-template-columns: minmax(0, 8fr) minmax(0, 4fr);
  }
}
</style>
