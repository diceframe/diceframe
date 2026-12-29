<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetAdjudication, RulesetAdjudicationDeclaration } from '@/features/rulesets/contracts/playContract'
import { DECLARATION_KIND_KEYS, autoFactSlotKey } from './adjudicationSupport'
import { wishBranchLabel } from '@/features/rulesets/dnd2024/wish/wishContract'

const props = withDefaults(defineProps<{
  adjudications: RulesetAdjudication[]
  isGm?: boolean
  busy?: boolean
}>(), {
  isGm: false,
  busy: false,
})

const emit = defineEmits<{
  resolve: [payload: { adjudication_id: string; text: string }]
}>()

const { t } = useAppLocale()
const drafts = reactive<Record<string, string>>({})

watch(
  () => props.adjudications.map(item => item.adjudication_id),
  (ids) => {
    for (const id of ids) {
      if (!(id in drafts)) drafts[id] = ''
    }
  },
  { immediate: true },
)

const pending = computed(() => props.adjudications.filter(item => item.status === 'pending'))
const resolved = computed(() => props.adjudications.filter(item => item.status !== 'pending'))

function kindLabel(kind: string): string {
  const key = DECLARATION_KIND_KEYS[String(kind || '')]
  return key ? t(key) : String(kind || '')
}

function factLabel(slot: string): string {
  const key = autoFactSlotKey(String(slot || ''))
  return key ? t(key) : String(slot || '')
}

function declarationLine(declaration: RulesetAdjudicationDeclaration): string {
  const label = String(declaration.label || '')
  return `${kindLabel(declaration.kind)}: ${label}`
}

function componentsText(components?: string[]): string {
  return (components || []).map(item => String(item)).join(', ')
}

function submit(item: RulesetAdjudication): void {
  emit('resolve', {
    adjudication_id: item.adjudication_id,
    text: drafts[item.adjudication_id] || '',
  })
}
</script>

<template>
  <section
    v-if="adjudications.length"
    class="space-y-2"
    data-testid="field-adjudications"
  >
    <template v-if="isGm">
      <div class="space-y-2" data-testid="field-adjudications-gm">
        <h4 class="text-xs font-bold text-[var(--text-primary)]">{{ t('fieldAdjudicationGmTitle') }}</h4>
        <p v-if="!pending.length" class="text-[11px] text-[var(--text-muted)]">
          {{ t('fieldAdjudicationNone') }}
        </p>
        <article
          v-for="item in pending"
          :key="item.adjudication_id"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-3 space-y-2"
          data-testid="adjudication-gm-card"
          :data-adjudication-id="item.adjudication_id"
        >
          <header class="flex flex-wrap items-center gap-1.5">
            <span class="text-xs font-semibold text-[var(--text-primary)]">
              {{ item.spell_name }} ({{ t('fieldSpellLevelTag', { level: item.level ?? item.slot_level ?? 0 }) }})
            </span>
            <span class="rounded bg-[var(--accent-soft)] px-1.5 py-0.5 text-[11px] text-[var(--accent-strong)]">
              {{ t('fieldAdjudicationPending') }}
            </span>
          </header>
          <p class="text-[11px] text-[var(--text-muted)]">
            {{ t('fieldAdjudicationCaster') }}: {{ item.actor_id }} ·
            {{ t('fieldAdjudicationSlot') }}: {{ t('fieldSpellLevelTag', { level: item.slot_level ?? item.level ?? 0 }) }}
            <template v-if="item.ritual"> · {{ t('fieldSpellRitual') }}</template>
          </p>
          <p v-if="item.description" class="whitespace-pre-line text-xs leading-relaxed text-[var(--text-secondary)]">
            {{ item.description }}
          </p>
          <p v-if="item.branch" class="text-[11px] text-[var(--text-secondary)]" data-testid="adjudication-branch">
            <span class="font-semibold">{{ t('fieldAdjudicationBranch') }}:</span> {{ wishBranchLabel(item.branch, t) }}
          </p>
          <p v-if="item.request_text" class="whitespace-pre-line text-[11px] text-[var(--text-primary)]" data-testid="adjudication-wish-text">
            <span class="font-semibold">{{ t('fieldAdjudicationWish') }}:</span> {{ item.request_text }}
          </p>
          <p v-if="item.hint" class="rounded bg-[var(--bg-surface-2)] px-2 py-1.5 text-[11px] text-[var(--text-secondary)]">
            <span class="font-semibold">{{ t('fieldAdjudicationGmHint') }}:</span> {{ item.hint }}
          </p>
          <div v-if="item.declarations?.length" class="space-y-1">
            <p class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('fieldAdjudicationDeclarations') }}</p>
            <ul class="list-disc pl-4 text-[11px] text-[var(--text-secondary)]">
              <li v-for="(declaration, index) in item.declarations" :key="index">
                {{ declarationLine(declaration) }}
              </li>
            </ul>
          </div>
          <div v-if="item.auto_facts?.length" class="space-y-1">
            <p class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('fieldAdjudicationAppliedFacts') }}</p>
            <ul class="list-disc pl-4 text-[11px] text-[var(--text-secondary)]">
              <li v-for="(fact, index) in item.auto_facts" :key="index">
                {{ factLabel(fact.slot) }} ({{ fact.id || fact.fact_id || '-' }})
              </li>
            </ul>
          </div>
          <p
            v-if="item.material_check === 'needs_gm'"
            class="rounded bg-[var(--danger-soft)] px-2 py-1.5 text-[11px] text-[var(--danger)]"
            data-testid="adjudication-material-warning"
          >
            {{ t('fieldAdjudicationMaterialWarning') }}
          </p>
          <p v-if="componentsText(item.components)" class="text-[11px] text-[var(--text-secondary)]">
            <span class="text-[var(--text-muted)]">{{ t('fieldSpellComponents') }}:</span>
            {{ componentsText(item.components) }}
            <template v-if="item.material_text"> · {{ t('fieldSpellMaterial') }}: {{ item.material_text }}</template>
          </p>
          <div class="space-y-1.5">
            <label class="text-[11px] font-medium text-[var(--text-secondary)]" :for="`adjudication-answer-${item.adjudication_id}`">
              {{ t('fieldAdjudicationAnswerLabel') }}
            </label>
            <DfTextarea
              :id="`adjudication-answer-${item.adjudication_id}`"
              v-model="drafts[item.adjudication_id]"
              :rows="3"
              :placeholder="t('fieldAdjudicationAnswerPlaceholder')"
              :data-testid="`adjudication-answer-${item.adjudication_id}`"
            />
            <DfButton
              size="xs"
              variant="primary"
              :disabled="busy"
              :data-testid="`adjudication-submit-${item.adjudication_id}`"
              @click="submit(item)"
            >
              {{ t('fieldAdjudicationSubmit') }}
            </DfButton>
          </div>
        </article>
        <article
          v-for="item in resolved"
          :key="item.adjudication_id"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/40 p-3 space-y-1"
          data-testid="adjudication-gm-resolved"
        >
          <header class="flex flex-wrap items-center gap-1.5">
            <span class="text-xs font-semibold text-[var(--text-secondary)]">
              {{ item.spell_name }} ({{ t('fieldSpellLevelTag', { level: item.level ?? item.slot_level ?? 0 }) }})
            </span>
            <span class="rounded bg-[var(--bg-surface-2)] px-1.5 py-0.5 text-[11px] text-[var(--text-muted)]">
              {{ t('fieldAdjudicationResolved') }}
            </span>
          </header>
          <p class="whitespace-pre-line text-[11px] text-[var(--text-secondary)]">
            {{ item.text || t('fieldAdjudicationEmptyAnswer') }}
          </p>
          <p v-if="item.branch" class="text-[11px] text-[var(--text-secondary)]" data-testid="adjudication-branch">
            <span class="font-semibold">{{ t('fieldAdjudicationBranch') }}:</span> {{ wishBranchLabel(item.branch, t) }}
          </p>
          <p v-if="item.request_text" class="whitespace-pre-line text-[11px] text-[var(--text-primary)]" data-testid="adjudication-wish-text">
            <span class="font-semibold">{{ t('fieldAdjudicationWish') }}:</span> {{ item.request_text }}
          </p>
        </article>
      </div>
    </template>

    <div v-else class="space-y-2" data-testid="field-adjudications-player">
      <article
        v-for="item in adjudications"
        :key="item.adjudication_id"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 p-3 space-y-1.5"
        data-testid="adjudication-player-card"
        :data-adjudication-id="item.adjudication_id"
      >
        <header class="flex flex-wrap items-center gap-1.5">
          <span class="text-xs font-semibold text-[var(--text-primary)]">
            {{ item.spell_name }} ({{ t('fieldSpellLevelTag', { level: item.level ?? item.slot_level ?? 0 }) }})
          </span>
          <span
            class="rounded px-1.5 py-0.5 text-[11px]"
            :class="item.status === 'pending'
              ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]'
              : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
          >
            {{ item.status === 'pending' ? t('fieldAdjudicationPending') : t('fieldAdjudicationResolved') }}
          </span>
        </header>
        <div v-if="item.branch" class="text-[11px] text-[var(--text-secondary)]" data-testid="adjudication-branch">
          <span class="font-semibold">{{ t('fieldAdjudicationBranch') }}:</span> {{ wishBranchLabel(item.branch, t) }}
        </div>
        <div v-if="item.request_text" class="text-[11px] text-[var(--text-primary)]" data-testid="adjudication-wish-text">
          <span class="font-semibold">{{ t('fieldAdjudicationWish') }}:</span> {{ item.request_text }}
        </div>
        <div v-if="item.declarations?.length" class="text-[11px] text-[var(--text-secondary)]">
          <span class="font-semibold">{{ t('fieldAdjudicationDeclarations') }}:</span>
          {{ item.declarations.map(declarationLine).join('; ') }}
        </div>
        <div v-if="item.auto_facts?.length" class="text-[11px] text-[var(--text-secondary)]">
          <span class="font-semibold">{{ t('fieldAdjudicationAppliedFacts') }}:</span>
          {{ item.auto_facts.map(fact => `${factLabel(fact.slot)} (${fact.id || fact.fact_id || '-'})`).join('; ') }}
        </div>
        <p
          v-if="item.status !== 'pending'"
          class="whitespace-pre-line rounded bg-[var(--bg-surface-2)] px-2 py-1.5 text-xs leading-relaxed text-[var(--text-secondary)]"
          data-testid="adjudication-player-answer"
        >
          {{ item.text || t('fieldAdjudicationEmptyAnswer') }}
        </p>
      </article>
    </div>
  </section>
</template>
