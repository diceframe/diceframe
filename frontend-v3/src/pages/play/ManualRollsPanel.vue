<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Dices, Plus, RefreshCw, X } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'
import { useToastStore } from '@/stores/useToastStore'

const CHECK_ABILITY_IDS = ['str', 'dex', 'con', 'int', 'wis', 'cha'] as const
const CHECK_SKILL_IDS = [
  'acrobatics', 'animal_handling', 'arcana', 'athletics', 'deception', 'history',
  'insight', 'intimidation', 'investigation', 'medicine', 'nature', 'perception',
  'performance', 'persuasion', 'religion', 'sleight_of_hand', 'stealth', 'survival',
] as const

interface ManualRollCheckSpec {
  ability?: string
  skill?: string
  dc?: number
  advantage_sources?: string[]
  disadvantage_sources?: string[]
  passive?: boolean
}

interface ManualRollResultItem {
  total: number
  target?: number | null
  verdict?: string
  passive?: boolean
  advantage_sources?: string[]
  disadvantage_sources?: string[]
}

interface ManualRollItem {
  id: string
  label?: string
  formula?: string
  purpose?: string
  status?: string
  visibility?: string
  target?: number | null
  check?: ManualRollCheckSpec
  target_uids?: string[]
  target_names?: Record<string, string>
  results?: Record<string, ManualRollResultItem>
}

const props = defineProps<{
  open: boolean
  gameKey: string
  runId?: string
  actorId?: string
  isGm: boolean
  players: PlayerSeat[]
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const requests = ref<ManualRollItem[]>([])
const loading = ref(false)
const busy = ref(false)

// GM create form
const label = ref('')
const formula = ref('1d20')
const purpose = ref<'free' | 'check' | 'contest'>('free')
const target = ref<number | null>(null)
const comparison = ref<'auto' | 'at_least' | 'at_most'>('auto')
const visibility = ref<'party' | 'private'>('party')
const includeInAi = ref(true)
const targetUids = ref<string[]>([])
const checkAbility = ref('')
const checkSkill = ref('')
const checkAdvantage = ref('')
const checkDisadvantage = ref('')
const checkPassive = ref(false)

function splitSources(text: string): string[] {
  return text.split(/[,，\n]/).map(item => item.trim()).filter(Boolean).slice(0, 8)
}

const usesStructuredCheck = computed(() => (
  purpose.value === 'check' && Boolean(checkAbility.value || checkSkill.value)
))

function localizedSkillLabel(id: string): string {
  const key = `dndSkill_${id}`
  const translated = t(key)
  return translated !== key ? translated : id.replace(/_/g, ' ')
}

const sortedRequests = computed(() => [...requests.value].reverse())

async function loadRequests() {
  if (!props.gameKey) return
  loading.value = true
  try {
    const res = await gamesApi.rollRequests(props.gameKey)
    requests.value = (res.requests || []) as ManualRollItem[]
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

function toggleTarget(uid: string) {
  if (targetUids.value.includes(uid)) targetUids.value = targetUids.value.filter(id => id !== uid)
  else targetUids.value = [...targetUids.value, uid]
}

async function createRequest() {
  if (!props.isGm || !props.gameKey || busy.value) return
  if (!targetUids.value.length) {
    toast.error(t('manualRollChooseTarget'))
    return
  }
  if (purpose.value === 'check' && (target.value === null || !Number.isFinite(target.value))) {
    toast.error(t('apiErrors.manual_rolls_target_required'))
    return
  }
  const advantage = splitSources(checkAdvantage.value)
  const disadvantage = splitSources(checkDisadvantage.value)
  const structuredCheck = usesStructuredCheck.value && target.value !== null
    ? {
        ability: checkAbility.value,
        skill: checkSkill.value,
        dc: Number(target.value),
        ...(advantage.length ? { advantage_sources: advantage } : {}),
        ...(disadvantage.length ? { disadvantage_sources: disadvantage } : {}),
        ...(checkPassive.value ? { passive: true } : {}),
      }
    : undefined
  busy.value = true
  try {
    await gamesApi.createRollRequest(props.gameKey, {
      operation_id: `mr_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
      run_id: props.runId || '',
      formula: formula.value.trim() || '1d20',
      label: label.value.trim(),
      purpose: purpose.value,
      ...(purpose.value === 'check' && target.value !== null ? { target: target.value, comparison: comparison.value } : {}),
      ...(structuredCheck ? { check: structuredCheck } : {}),
      ...(purpose.value === 'free' ? { include_in_ai_context: includeInAi.value } : {}),
      target_uids: targetUids.value,
      visibility: visibility.value,
    })
    label.value = ''
    checkAdvantage.value = ''
    checkDisadvantage.value = ''
    checkPassive.value = false
    toast.success(t('manualRollCreated'))
    await loadRequests()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function resolveRoll(req: ManualRollItem, uid: string) {
  if (busy.value) return
  busy.value = true
  try {
    await gamesApi.resolveRoll(props.gameKey, req.id, {
      ...(props.runId ? { run_id: props.runId } : {}),
      target_uid: uid,
    })
    await loadRequests()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function cancelRoll(req: ManualRollItem) {
  if (busy.value) return
  busy.value = true
  try {
    await gamesApi.cancelRoll(props.gameKey, req.id, {
      ...(props.runId ? { run_id: props.runId } : {}),
    })
    await loadRequests()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

watch(() => props.open, (isOpen) => {
  if (isOpen) {
    targetUids.value = props.players.map(p => p.user_id)
    checkAbility.value = ''
    checkSkill.value = ''
    checkAdvantage.value = ''
    checkDisadvantage.value = ''
    checkPassive.value = false
    void loadRequests()
  }
})
</script>

<template>
  <DfModal :open="open" :title="t('manualRollsTitle')" width="max-w-xl" @close="emit('update:open', false)">
    <div class="space-y-4 max-h-[70vh] overflow-y-auto pr-1 text-xs">
      <!-- GM Request Composer -->
      <div v-if="isGm" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3.5 space-y-3">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--accent-strong)] inline-flex items-center gap-1.5">
            <Plus class="h-3.5 w-3.5" />
            <span>{{ t('manualRollRequestAction') }}</span>
          </strong>
          <DfButton size="xs" variant="ghost" :loading="loading" @click="loadRequests">
            <RefreshCw class="h-3.5 w-3.5" />
          </DfButton>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div class="space-y-1">
            <label class="text-[var(--text-muted)]">{{ t('reason') }}</label>
            <DfInput v-model="label" :placeholder="t('optional')" />
          </div>
          <div class="space-y-1">
            <label class="text-[var(--text-muted)]">{{ t('diceFormula') }}</label>
            <DfInput v-model="formula" placeholder="1d20+2" />
          </div>
          <div class="space-y-1">
            <label class="text-[var(--text-muted)]">{{ t('manualRollPurpose') }}</label>
            <select v-model="purpose" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)]">
              <option value="free">{{ t('freeRoll') }}</option>
              <option value="check">{{ t('checkLabel') }}</option>
              <option value="contest">{{ t('manualRollContest') }}</option>
            </select>
          </div>
          <div class="space-y-1">
            <label class="text-[var(--text-muted)]">{{ t('rollVisibilityParty') }}</label>
            <select v-model="visibility" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)]">
              <option value="party">{{ t('rollVisibilityParty') }}</option>
              <option value="private">{{ t('rollVisibilityPrivate') }}</option>
            </select>
          </div>
        </div>

        <div v-if="purpose === 'check'" class="space-y-2.5">
          <div class="grid grid-cols-2 gap-2.5">
            <div class="space-y-1">
              <label class="text-[var(--text-muted)]">{{ t('manualRollDcTarget') }}</label>
              <input v-model.number="target" type="number" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 font-mono text-xs text-[var(--text-primary)]">
            </div>
            <div class="space-y-1">
              <label class="text-[var(--text-muted)]">{{ t('manualRollComparison') }}</label>
              <select v-model="comparison" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)]">
                <option value="auto">{{ t('manualRollComparisonAuto') }}</option>
                <option value="at_least">&gt;=</option>
                <option value="at_most">&lt;=</option>
              </select>
            </div>
            <div class="space-y-1">
              <label class="text-[var(--text-muted)]">{{ t('manualRollAbilityLabel') }}</label>
              <select v-model="checkAbility" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)]">
                <option value="">{{ t('manualRollUseFormulaOnly') }}</option>
                <option v-for="ab in CHECK_ABILITY_IDS" :key="ab" :value="ab">
                  {{ localizeAttrKey(ab, t) }}
                </option>
              </select>
            </div>
            <div class="space-y-1">
              <label class="text-[var(--text-muted)]">{{ t('manualRollSkillLabel') }}</label>
              <select v-model="checkSkill" class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)]">
                <option value="">{{ t('none') }}</option>
                <option v-for="sk in CHECK_SKILL_IDS" :key="sk" :value="sk">
                  {{ localizedSkillLabel(sk) }}
                </option>
              </select>
            </div>
          </div>

          <div v-if="usesStructuredCheck" class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 p-2.5">
            <div class="space-y-1">
              <label class="text-[11px] text-[var(--text-muted)]">{{ t('manualRollAdvantageSources') }}</label>
              <DfInput v-model="checkAdvantage" :placeholder="t('manualRollSourcesPlaceholder')" />
            </div>
            <div class="space-y-1">
              <label class="text-[11px] text-[var(--text-muted)]">{{ t('manualRollDisadvantageSources') }}</label>
              <DfInput v-model="checkDisadvantage" :placeholder="t('manualRollSourcesPlaceholder')" />
            </div>
            <label class="sm:col-span-2 inline-flex items-center gap-2 text-[11px] text-[var(--text-secondary)] cursor-pointer">
              <input v-model="checkPassive" type="checkbox" class="accent-[var(--accent)]" data-testid="manual-roll-passive">
              <span>{{ t('manualRollPassiveCheck') }}</span>
            </label>
          </div>
        </div>

        <div class="space-y-1">
          <span class="text-[var(--text-muted)]">{{ t('party') }}</span>
          <div class="flex flex-wrap gap-2">
            <label v-for="p in players" :key="p.user_id" class="inline-flex items-center gap-1.5 cursor-pointer text-[var(--text-secondary)]">
              <input type="checkbox" class="accent-[var(--accent)]" :checked="targetUids.includes(p.user_id)" @change="toggleTarget(p.user_id)">
              <span>{{ p.character_name || p.user_id }}</span>
            </label>
          </div>
        </div>

        <div class="flex items-center justify-between gap-2 pt-1">
          <label v-if="purpose === 'free'" class="inline-flex items-center gap-1.5 text-[var(--text-secondary)] cursor-pointer">
            <input v-model="includeInAi" type="checkbox" class="accent-[var(--accent)]">
            <span>{{ t('rollIncludeInAi') }}</span>
          </label>
          <span v-else />
          <DfButton size="xs" variant="primary" :loading="busy" @click="createRequest">
            <Dices class="h-3.5 w-3.5" />
            <span>{{ t('send') }}</span>
          </DfButton>
        </div>
      </div>

      <!-- History & Pending Roll Requests -->
      <div class="space-y-2">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--text-secondary)]">{{ t('rollHistoryTitle') }} ({{ sortedRequests.length }})</strong>
        </div>
        <p v-if="!sortedRequests.length && !loading" class="py-6 text-center text-[var(--text-muted)]">{{ t('none') }}</p>
        <article
          v-for="req in sortedRequests"
          :key="req.id"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2"
        >
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--text-primary)] truncate">{{ req.label || req.formula || req.id }}</strong>
            <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[10.5px] text-[var(--accent-strong)]">
              {{ req.formula }} · {{ req.status || 'pending' }}
            </span>
          </div>
          <div v-if="req.check?.passive || req.check?.advantage_sources?.length || req.check?.disadvantage_sources?.length" class="flex flex-wrap gap-1 text-[10.5px]">
            <span v-if="req.check?.passive" class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium">
              {{ t('manualRollPassiveBadge') }}
            </span>
            <span
              v-for="src in (req.check?.advantage_sources || [])"
              :key="`adv-${src}`"
              class="px-1.5 py-0.5 rounded bg-[var(--success-soft)] text-[var(--success)]"
            >
              + {{ src }}
            </span>
            <span
              v-for="src in (req.check?.disadvantage_sources || [])"
              :key="`dis-${src}`"
              class="px-1.5 py-0.5 rounded bg-[var(--danger-soft)] text-[var(--danger)]"
            >
              - {{ src }}
            </span>
          </div>
          <div v-if="req.results && Object.keys(req.results).length" class="space-y-1 text-[11px] font-mono text-[var(--text-secondary)]">
            <div v-for="(res, uid) in req.results" :key="uid">
              {{ req.target_names?.[uid] || uid }}: <strong class="text-[var(--accent-strong)]">{{ res.total }}</strong>
              <span v-if="res.target != null"> / {{ res.target }}</span>
              <span v-if="res.passive" class="ml-1 text-[var(--accent-strong)]">[{{ t('manualRollPassiveBadge') }}]</span>
              <span v-if="res.verdict"> · {{ res.verdict }}</span>
            </div>
          </div>
          <div v-if="req.status === 'pending'" class="flex flex-wrap items-center gap-1.5 pt-1">
            <template v-if="isGm">
              <DfButton
                v-for="uid in (req.target_uids || [])"
                :key="uid"
                size="xs"
                variant="outline"
                :disabled="busy || Boolean(req.results?.[uid])"
                @click="resolveRoll(req, uid)"
              >
                <Dices class="h-3 w-3" />
                <span>{{ req.target_names?.[uid] || uid }}</span>
              </DfButton>
              <DfButton size="xs" variant="danger" :disabled="busy" @click="cancelRoll(req)">
                <X class="h-3 w-3" />
                <span>{{ t('cancel') }}</span>
              </DfButton>
            </template>
            <DfButton
              v-else-if="actorId && req.target_uids?.includes(actorId) && !req.results?.[actorId]"
              size="xs"
              variant="primary"
              :disabled="busy"
              @click="resolveRoll(req, actorId)"
            >
              <Dices class="h-3.5 w-3.5" />
              <span>{{ t('rollAction') }}</span>
            </DfButton>
          </div>
        </article>
      </div>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('update:open', false)">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
