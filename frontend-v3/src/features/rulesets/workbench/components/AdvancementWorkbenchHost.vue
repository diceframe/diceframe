<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { errorMessage } from '@/api/client'
import { rulesetGameplayApi, type JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import AdvancementWorkbenchSession from './AdvancementWorkbenchSession.vue'
import { pendingSubclassOptions, resolveAdvancementSession } from '../advancementHost'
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
}>(), {
  ruleId: '',
  language: '',
  cardId: '',
  gameKey: '',
  userId: '',
  api: undefined,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  applied: [character: JsonRecord]
}>()

const { t } = useAppLocale()

const resolution = computed(() => (props.open ? resolveAdvancementSession(props) : null))
const session = computed(() => (resolution.value?.kind === 'ready' ? resolution.value.session : null))

const pendingRow = ref<JsonRecord | null>(null)
const pendingOptions = computed(() => pendingSubclassOptions(pendingRow.value))
const pendingSubclass = ref('')
const pendingRevision = ref(0)
const pendingBusy = ref(false)
const pendingError = ref('')
const pendingChecked = ref(false)
let pendingSeq = 0

function resetPending(): void {
  pendingSeq += 1
  pendingRow.value = null
  pendingSubclass.value = ''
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
    const row = (Array.isArray(res.missing) ? res.missing : [])
      .find((item) => pendingSubclassOptions(item as JsonRecord) !== null)
    pendingRow.value = row ? (row as JsonRecord) : null
  } catch {
    if (seq === pendingSeq) pendingRow.value = null
  } finally {
    if (seq === pendingSeq) pendingChecked.value = true
  }
}

async function completePending(): Promise<void> {
  if (!props.cardId || !pendingSubclass.value || pendingBusy.value) return
  const seq = pendingSeq
  pendingBusy.value = true
  pendingError.value = ''
  try {
    const opId = globalThis.crypto?.randomUUID?.() || `repair-${Date.now()}`
    const res = await rulesetGameplayApi.completeCardChoices(
      props.cardId,
      { subclass_ref: pendingSubclass.value },
      pendingRevision.value,
      opId,
    )
    if (seq !== pendingSeq || !props.open) return
    emit('applied', (res.character || props.character) as JsonRecord)
    emit('update:open', false)
  } catch (err) {
    if (seq === pendingSeq) pendingError.value = errorMessage(err)
  } finally {
    if (seq === pendingSeq) pendingBusy.value = false
  }
}

function onApplied(character: JsonRecord): void {
  emit('applied', character)
  emit('update:open', false)
}

function close(): void {
  emit('update:open', false)
}

watch(
  () => [props.open, props.cardId] as const,
  ([open]) => {
    if (open) void refreshPending()
    else resetPending()
  },
  { immediate: true },
)
</script>

<template>
  <DfModal
    :open="open"
    :title="t('advModalTitle')"
    width="max-w-6xl"
    @update:open="emit('update:open', $event)"
  >
    <div data-testid="advancement-workbench-host" class="space-y-3">
      <section
        v-if="pendingOptions"
        data-testid="advancement-pending-repair"
        class="space-y-2 rounded-xl border border-[var(--warning)]/50 bg-[var(--warning-soft)]/40 p-3"
      >
        <p class="text-xs font-semibold text-[var(--text-primary)]">{{ t('advPendingChoicesTitle') }}</p>
        <div class="flex flex-wrap items-end gap-2">
          <label class="min-w-[200px] flex-1 space-y-1 text-[11px] text-[var(--text-secondary)]">
            <span>{{ t('advChooseSubclass') }}</span>
            <DfSelect v-model="pendingSubclass" size="xs" :aria-label="t('advChooseSubclass')">
              <option value="" disabled>{{ t('advChoosePlaceholder') }}</option>
              <option v-for="option in pendingOptions" :key="option.value" :value="option.value">
                {{ option.label }}
              </option>
            </DfSelect>
          </label>
          <DfButton
            size="xs"
            variant="primary"
            data-testid="advancement-complete-pending"
            :disabled="!pendingSubclass"
            :loading="pendingBusy"
            @click="completePending"
          >
            {{ t('advCompleteSubclass') }}
          </DfButton>
        </div>
        <p v-if="pendingError" data-testid="advancement-pending-error" class="text-[11px] text-[var(--danger)]">
          {{ pendingError }}
        </p>
      </section>

      <AdvancementWorkbenchSession
        v-if="session && pendingChecked && !pendingOptions"
        :key="session.key"
        :rule-id="session.ruleId"
        :content-locale="session.contentLocale"
        :target="session.target"
        :target-level="session.targetLevel"
        :api="api"
        @applied="onApplied"
      />
      <p
        v-else-if="session && !pendingChecked"
        data-testid="advancement-host-loading"
        class="text-xs text-[var(--text-muted)]"
      >
        {{ t('loading') }}…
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
