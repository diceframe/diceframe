<script setup lang="ts">
import { computed, ref } from 'vue'
import { AlertCircle, CheckCircle2, Dices, RefreshCw, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import {
  formatWorkbenchError,
  formatWorkbenchIssue,
  getDraftPath,
  requirementDraftKey,
  useCharacterWorkbench,
  type AbilityKey,
  type ContentLocale,
  type Requirement,
} from '@/features/rulesets/workbench'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'

const props = withDefaults(defineProps<{
  ruleId: string
  language?: string
  initialName?: string
  initialBackground?: string
}>(), {
  language: 'zh-CN',
  initialName: '',
  initialBackground: '',
})

const emit = defineEmits<{
  submit: [character: Record<string, unknown>]
  cancel: []
}>()

const { t } = useAppLocale()
const contentLocale: ContentLocale = props.language.startsWith('en') ? 'en' : 'zh-CN'

const wb = useCharacterWorkbench({
  ruleId: props.ruleId,
  mode: 'creation',
  contentLocale,
  scope: `create-${Date.now().toString(36)}`,
  storage: null,
  migrateLegacy: false,
})

if (props.initialName) wb.setDraftField('name', props.initialName)
if (props.initialBackground) wb.setPersonaField('backstory', props.initialBackground)

const ABILITY_KEYS: AbilityKey[] = ['str', 'dex', 'con', 'int', 'wis', 'cha']
const submitting = ref(false)
const localError = ref('')

const requirements = computed(() => wb.plan.value?.requirements || [])
const choiceReqs = computed(() =>
  requirements.value.filter(r => r.kind !== 'abilities' && r.kind !== 'persona' && (r.options?.length || r.kind === 'text')),
)
const abilityReq = computed(() => wb.abilityRequirement.value)
const issues = computed(() => wb.issues.value || [])
const isReady = computed(() => wb.readiness.value === 'ready' && wb.evaluationStatus.value === 'fresh')

function draftKeyOf(req: Requirement): string {
  return requirementDraftKey(req) || req.id
}

function selectedValues(req: Requirement): string[] {
  const key = draftKeyOf(req)
  const val = getDraftPath(wb.draft.value, key)
  if (Array.isArray(val)) return val.map(String)
  if (typeof val === 'string' && val) return [val]
  return []
}

function isMultiSelect(req: Requirement): boolean {
  return (req.max_selections ?? 1) > 1 || req.kind === 'skill' || req.kind === 'spell' || req.kind === 'equipment'
}

function toggleOption(req: Requirement, refId: string) {
  const key = draftKeyOf(req)
  if (!isMultiSelect(req)) {
    const cur = selectedValues(req)[0]
    wb.setDraftField(key, cur === refId ? undefined : refId)
    return
  }
  const cur = selectedValues(req)
  const exists = cur.includes(refId)
  if (exists) {
    wb.setDraftField(key, cur.filter(x => x !== refId))
    return
  }
  const max = req.max_selections ?? 99
  if (cur.length >= max) {
    wb.setDraftField(key, [...cur.slice(1), refId])
  } else {
    wb.setDraftField(key, [...cur, refId])
  }
}

function abilityMethod(): string {
  return String(getDraftPath(wb.draft.value, 'ability_method') || abilityReq.value?.abilities?.default_method || 'standard_array')
}

function setAbilityMethod(methodId: string) {
  wb.setDraftField('ability_method', methodId)
}

function abilityValue(key: AbilityKey): number {
  const val = getDraftPath(wb.draft.value, `base_abilities.${key}`)
  return typeof val === 'number' && Number.isFinite(val) ? val : 10
}

async function handleRoll() {
  localError.value = ''
  const res = await wb.rollAbilities({ confirmReplaceAdjusted: true })
  if (res.status === 'failed' && res.error) {
    localError.value = formatWorkbenchError(t, res.error)
  }
}

async function handleCommit() {
  if (submitting.value) return
  submitting.value = true
  localError.value = ''
  try {
    await wb.flushScheduled()
    const res = await wb.commit()
    if (!res) {
      if (wb.lastError.value) localError.value = formatWorkbenchError(t, wb.lastError.value)
      return
    }
    const char = res.character || {}
    emit('submit', {
      ...char,
      character_name: String(char.character_name || char.name || getDraftPath(wb.draft.value, 'name') || ''),
      ruleset_character: char.ruleset_character || char,
    })
  } finally {
    submitting.value = false
  }
}

const errorMessageText = computed(() =>
  localError.value || (wb.lastError.value ? formatWorkbenchError(t, wb.lastError.value) : ''),
)
</script>

<template>
  <div class="space-y-4 text-xs" data-testid="authoritative-character-builder">
    <!-- Top Status & Identity Bar -->
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
      <label class="flex-1 min-w-[200px] space-y-1">
        <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('characterName') }}</span>
        <DfInput
          :model-value="String(getDraftPath(wb.draft.value, 'name') || '')"
          :placeholder="t('characterNamePlaceholder')"
          @update:model-value="wb.setDraftField('name', String($event))"
        />
      </label>
      <div class="flex items-center gap-2 pt-4 sm:pt-0">
        <span
          class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold"
          :class="isReady ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--warning-soft)] text-[var(--warning)]'"
        >
          <CheckCircle2 v-if="isReady" class="h-3.5 w-3.5" />
          <AlertCircle v-else class="h-3.5 w-3.5" />
          <span>{{ isReady ? t('ready') : t('builderIncompleteHint') }}</span>
        </span>
        <DfButton size="xs" variant="ghost" :loading="wb.planStatus.value === 'loading'" @click="wb.refresh()">
          <RefreshCw class="h-3.5 w-3.5" />
        </DfButton>
      </div>
    </div>

    <div v-if="wb.planStatus.value === 'loading' && !wb.plan.value" class="py-10 text-center text-[var(--text-muted)]">
      {{ t('loading') }}
    </div>

    <div v-else class="space-y-4 max-h-[54vh] overflow-y-auto pr-1">
      <!-- Ruleset Choices (Class, Species, Background, Skills, Equipment, Spells...) -->
      <section
        v-for="req in choiceReqs"
        :key="req.id"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-3.5 space-y-2.5"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="space-y-0.5">
            <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
              <span>{{ req.title }}</span>
              <span v-if="req.required" class="text-[10px] px-1.5 py-0.2 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)]">
                {{ t('requiredBadge') }}
              </span>
            </div>
            <p v-if="req.guidance || req.description" class="text-[11px] text-[var(--text-muted)]">
              {{ req.guidance || req.description }}
            </p>
          </div>
          <span v-if="isMultiSelect(req)" class="font-mono text-[11px] text-[var(--text-muted)]">
            {{ selectedValues(req).length }} / {{ req.max_selections || '∞' }}
          </span>
        </div>

        <DfInput
          v-if="req.kind === 'text'"
          :model-value="String(getDraftPath(wb.draft.value, draftKeyOf(req)) || '')"
          @update:model-value="wb.setDraftField(draftKeyOf(req), String($event))"
        />

        <div v-else-if="req.options?.length" class="flex flex-wrap gap-1.5">
          <button
            v-for="opt in req.options"
            :key="opt.ref"
            type="button"
            :disabled="opt.available === false"
            :title="opt.description || opt.name"
            class="px-2.5 py-1.5 rounded-lg border text-[11.5px] transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
            :class="selectedValues(req).includes(opt.ref)
              ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
            @click="toggleOption(req, opt.ref)"
          >
            {{ opt.name }}
          </button>
        </div>
      </section>

      <!-- Authoritative Abilities Section -->
      <section
        v-if="abilityReq?.abilities"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-3.5 space-y-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <strong class="text-[var(--text-primary)]">{{ abilityReq.title }}</strong>
          <div class="flex flex-wrap items-center gap-1.5">
            <button
              v-for="m in abilityReq.abilities.methods"
              :key="m.id"
              type="button"
              class="h-6 px-2.5 rounded-md border text-[11px] cursor-pointer"
              :class="abilityMethod() === m.id
                ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
              @click="setAbilityMethod(m.id)"
            >
              {{ m.id === 'standard_array' ? t('abilityMethodStandard') : m.id === 'point_buy' ? t('abilityMethodPointBuy') : t('abilityMethodRolled') }}
            </button>
            <DfButton size="xs" variant="outline" @click="wb.assignRecommendedAbilities()">
              <Sparkles class="h-3 w-3 text-[var(--accent-strong)]" />
              <span>{{ t('applyRecommendedAbilities') }}</span>
            </DfButton>
            <DfButton v-if="abilityMethod() === 'rolled'" size="xs" variant="accent-soft" :loading="wb.isRolling.value" @click="handleRoll">
              <Dices class="h-3.5 w-3.5" />
              <span>{{ t('rollAbilitiesAction') }}</span>
            </DfButton>
          </div>
        </div>

        <div class="grid grid-cols-3 sm:grid-cols-6 gap-2">
          <label
            v-for="key in ABILITY_KEYS"
            :key="key"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 space-y-1 text-center"
          >
            <span class="block text-[10.5px] font-semibold text-[var(--text-muted)]">{{ localizeAttrKey(key, t) }}</span>
            <DfInput
              type="number"
              :model-value="String(abilityValue(key))"
              class="text-center"
              @update:model-value="wb.setBaseAbility(key, Number($event) || 10)"
            />
          </label>
        </div>
      </section>

      <!-- Live Validation Issues -->
      <div
        v-if="issues.length"
        class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)]/45 p-3 space-y-1 text-[11px] text-[var(--warning)]"
      >
        <div v-for="(iss, idx) in issues.slice(0, 6)" :key="idx">
          • {{ formatWorkbenchIssue(t, iss) }}
        </div>
      </div>

      <p v-if="errorMessageText" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-[11px] text-[var(--danger)]">
        {{ errorMessageText }}
      </p>
    </div>

    <div class="flex items-center justify-end gap-2 pt-3 border-t border-[var(--border-subtle)]">
      <DfButton variant="ghost" @click="emit('cancel')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="submitting" :disabled="!isReady" @click="handleCommit">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('createSeatCommitAuthoritative') }}</span>
      </DfButton>
    </div>
  </div>
</template>
