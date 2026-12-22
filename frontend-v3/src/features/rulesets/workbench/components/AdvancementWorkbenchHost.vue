<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { errorMessage } from '@/api/client'
import { rulesetGameplayApi, type JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import AdvancementWorkbenchSession from './AdvancementWorkbenchSession.vue'
import AdvancementPendingRepair from './AdvancementPendingRepair.vue'
import {
  MAX_CHARACTER_LEVEL,
  characterLevelOf,
  clampGoalLevel,
  pendingAdvancementGroups,
  pendingInfoRows,
  pendingSpellRows,
  pendingSubclassRow,
  resolveAdvancementSession,
} from '../advancementHost'
import type { WorkbenchApi } from '../api'

const props = withDefaults(defineProps<{
  open: boolean
  character: JsonRecord
  ruleId?: string
  language?: string
  cardId?: string
  gameKey?: string
  userId?: string
  api?: WorkbenchApi
  targetLevel?: number
}>(), {
  ruleId: '',
  language: '',
  cardId: '',
  gameKey: '',
  userId: '',
  api: undefined,
  targetLevel: undefined,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  applied: [character: JsonRecord]
}>()

const { t } = useAppLocale()

const workingCharacter = ref<JsonRecord>(props.character)
const goalLevel = ref<number | null>(null)
const latestCommitted = ref<JsonRecord | null>(null)

const currentLevel = computed(() => characterLevelOf(workingCharacter.value))
const resolution = computed(() => (
  props.open
    ? resolveAdvancementSession({ ...props, character: workingCharacter.value })
    : null
))
const session = computed(() => (resolution.value?.kind === 'ready' ? resolution.value.session : null))

const goalOptions = computed(() => {
  const current = currentLevel.value
  if (current === null) return []
  const options: { value: number; label: string }[] = []
  for (let level = Math.min(MAX_CHARACTER_LEVEL, current + 1); level <= MAX_CHARACTER_LEVEL; level += 1) {
    options.push({ value: level, label: String(level) })
  }
  return options
})

const pendingRows = ref<JsonRecord[]>([])
const pendingRevision = ref(0)
const pendingBusy = ref(false)
const pendingError = ref('')
const pendingChecked = ref(false)
let pendingSeq = 0

const pendingGroups = computed(() => pendingAdvancementGroups(pendingRows.value))
const pendingSpells = computed(() => pendingSpellRows(pendingRows.value))
const pendingInfo = computed(() => pendingInfoRows(pendingRows.value))
const pendingHasActionable = computed(() => (
  pendingSubclassRow(pendingRows.value) !== null
  || pendingGroups.value.length > 0
  || pendingSpells.value.length > 0
))
const canShowPendingRepair = computed(() => (
  pendingChecked.value
  && pendingHasActionable.value
  && (session.value !== null || resolution.value?.kind === 'max-level')
))

function resetPending(): void {
  pendingSeq += 1
  pendingRows.value = []
  pendingRevision.value = 0
  pendingBusy.value = false
  pendingError.value = ''
  pendingChecked.value = false
}

async function refreshPending(): Promise<void> {
  resetPending()
  if (!props.cardId) {
    pendingChecked.value = true
    return
  }
  const seq = pendingSeq
  try {
    const res = await rulesetGameplayApi.fetchCardPendingChoices(props.cardId)
    if (seq !== pendingSeq || !props.open) return
    if (typeof res.revision === 'number') pendingRevision.value = res.revision
    pendingRows.value = (Array.isArray(res.missing) ? res.missing : []) as JsonRecord[]
  } catch {
    if (seq === pendingSeq) pendingRows.value = []
  } finally {
    if (seq === pendingSeq) pendingChecked.value = true
  }
}

async function completePending(repairs: Record<string, unknown>): Promise<void> {
  if (!props.cardId || pendingBusy.value) return
  const seq = pendingSeq
  pendingBusy.value = true
  pendingError.value = ''
  try {
    const opId = globalThis.crypto?.randomUUID?.() || `repair-${Date.now()}`
    const res = await rulesetGameplayApi.completeCardChoices(
      props.cardId,
      repairs,
      pendingRevision.value,
      opId,
    )
    if (seq !== pendingSeq || !props.open) return
    const applied = (res.character || props.character) as JsonRecord
    workingCharacter.value = applied
    latestCommitted.value = applied
    if (shouldContinueChainAfterRepair(applied)) {
      pendingBusy.value = false
      await refreshPending()
    } else {
      finishApplied()
    }
  } catch (err) {
    if (seq === pendingSeq) pendingError.value = errorMessage(err)
  } finally {
    if (seq === pendingSeq) pendingBusy.value = false
  }
}

function commitApplied(): void {
  if (latestCommitted.value) {
    const committed = latestCommitted.value
    latestCommitted.value = null
    emit('applied', committed)
  }
}

function finishApplied(): void {
  commitApplied()
  emit('update:open', false)
}

function resetChainState(): void {
  workingCharacter.value = props.character
  latestCommitted.value = null
  const level = characterLevelOf(props.character)
  goalLevel.value = level === null ? null : clampGoalLevel(level, props.targetLevel)
}

function onGoalChange(raw: string | number): void {
  const current = currentLevel.value
  if (current === null) return
  const numeric = typeof raw === 'number' ? raw : Number(raw)
  goalLevel.value = clampGoalLevel(current, numeric)
}

function onSessionApplied(character: JsonRecord): void {
  latestCommitted.value = character
  workingCharacter.value = character
  const nextLevel = characterLevelOf(character)
  const goal = goalLevel.value ?? currentLevel.value
  if (nextLevel === null || nextLevel >= MAX_CHARACTER_LEVEL || (goal !== null && nextLevel >= goal)) {
    finishApplied()
  }
}

function shouldContinueChainAfterRepair(character: JsonRecord): boolean {
  const level = characterLevelOf(character)
  const goal = goalLevel.value
  return level !== null && goal !== null && level < MAX_CHARACTER_LEVEL && goal > level + 1
}

function close(): void {
  commitApplied()
  emit('update:open', false)
}

function onOpenChange(value: boolean): void {
  if (!value) commitApplied()
  emit('update:open', value)
}

watch(
  () => [props.open, props.character, props.cardId, props.ruleId, props.language, props.gameKey, props.userId] as const,
  ([open]) => {
    if (!open) commitApplied()
    resetPending()
    resetChainState()
    if (open) void refreshPending()
  },
  { immediate: true },
)
</script>

<template>
  <DfModal
    :open="open"
    :title="t('advModalTitle')"
    width="max-w-6xl"
    @update:open="onOpenChange"
  >
    <div data-testid="advancement-workbench-host" class="space-y-3">
      <section
        v-if="open && currentLevel !== null && currentLevel < MAX_CHARACTER_LEVEL"
        data-testid="advancement-chain-header"
        class="flex flex-wrap items-end gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3"
      >
        <label class="min-w-[8rem] space-y-1 text-[11px] text-[var(--text-secondary)]">
          <span>{{ t('workbenchAdvancement.chainTargetLabel') }}</span>
          <DfSelect
            :model-value="goalLevel ?? ''"
            size="xs"
            :aria-label="t('workbenchAdvancement.chainTargetLabel')"
            :options="goalOptions"
            @update:model-value="onGoalChange"
          />
        </label>
        <p
          data-testid="advancement-chain-progress"
          class="text-xs text-[var(--text-secondary)]"
        >
          {{ t('workbenchAdvancement.chainProgress', {
            current: currentLevel,
            target: goalLevel ?? currentLevel + 1,
          }) }}
        </p>
      </section>

      <section
        v-if="open && pendingInfo.length"
        data-testid="advancement-pending-info"
        class="space-y-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-3"
      >
        <p class="text-xs font-semibold text-[var(--text-primary)]">
          {{ t('workbenchAdvancement.pendingInfoTitle') }}
        </p>
        <p
          v-for="row in pendingInfo"
          :key="`${row.id}:${row.level}`"
          class="text-[11px] text-[var(--text-secondary)]"
        >
          {{ t('workbenchAdvancement.pendingInfoLine', { level: row.level, reason: row.reason }) }}
        </p>
      </section>

      <AdvancementPendingRepair
        v-if="canShowPendingRepair"
        :missing="pendingRows"
        :busy="pendingBusy"
        :error-message="pendingError"
        @submit="completePending"
      />

      <AdvancementWorkbenchSession
        v-else-if="session && pendingChecked"
        :key="session.key"
        :rule-id="session.ruleId"
        :content-locale="session.contentLocale"
        :target="session.target"
        :target-level="session.targetLevel"
        :api="api"
        @applied="onSessionApplied"
      />
      <p
        v-else-if="session && !pendingChecked"
        data-testid="advancement-host-loading"
        class="text-xs text-[var(--text-muted)]"
      >
        {{ t('loading') }}…
      </p>
      <p
        v-else-if="resolution && resolution.kind === 'max-level'"
        data-testid="advancement-host-max-level"
        class="text-xs text-[var(--text-secondary)]"
      >
        {{ t('workbenchAdvancement.maxLevel') }}
      </p>
      <p
        v-else-if="resolution && resolution.kind === 'unavailable'"
        data-testid="advancement-host-unavailable"
        class="text-xs text-[var(--text-secondary)]"
      >
        {{ t('workbenchAdvancement.hostUnavailable') }}
      </p>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="close">{{ t('cancel') }}</DfButton>
    </template>
  </DfModal>
</template>
