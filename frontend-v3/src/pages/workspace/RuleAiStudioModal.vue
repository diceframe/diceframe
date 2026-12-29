<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { History, Redo2, Save, Send, Sparkles, Undo2 } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTabs from '@/components/ui/DfTabs.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import type { RuleDraftDiffItem } from '@/api/modules/generation'
import type { RuleSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleTitle } from '@/lib/ruleDisplay'
import { useToastStore } from '@/stores/useToastStore'
import RuleAiDraftPreview from './RuleAiDraftPreview.vue'
import { useRuleAiSession } from './useRuleAiSession'

const props = withDefaults(defineProps<{
  open: boolean
  allRules: RuleSummary[]
  initialRule?: RuleSummary | null
  initialSourceRuleId?: string
  initialPrompt?: string
}>(), {
  initialRule: null,
  initialSourceRuleId: '',
  initialPrompt: '',
})

const emit = defineEmits<{
  close: []
  saved: [ruleId: string]
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()
const session = useRuleAiSession()

const promptInput = ref('')
const mobilePane = ref<'chat' | 'preview'>('chat')
const chatScrollRef = ref<HTMLElement | null>(null)

const mobileTabs = computed(() => [
  { id: 'chat', label: t('ruleAiMobileChatTab') },
  { id: 'preview', label: t('ruleAiMobilePreviewTab') },
])

const starterChips = computed(() => [
  t('ruleAiStarterCultivation'),
  t('ruleAiStarterCyberpunk'),
  t('ruleAiStarterMystery'),
])

const refineChips = computed(() => [
  t('ruleAiRefineTrimAttrs'),
  t('ruleAiRefineAddResource'),
  t('ruleAiRefineHardcoreHp'),
])

watch(
  () => [props.open, props.initialRule?.rule_id, props.initialSourceRuleId] as const,
  async ([isOpen]) => {
    if (!isOpen) {
      promptInput.value = ''
      session.cancelPending()
      return
    }
    mobilePane.value = 'chat'
    void session.loadCapabilities()
    if (props.initialRule) {
      promptInput.value = ''
      await session.resetForExistingRule(props.initialRule, locale.value)
    } else {
      const defaultSource = props.initialSourceRuleId || props.allRules[0]?.rule_id || 'freeform_fantasy'
      session.resetCreate(defaultSource)
      promptInput.value = props.initialPrompt || ''
    }
  },
  { immediate: true },
)

const formattedValidationErrors = computed(() =>
  session.draftValidationIssues.value.map(issue => t(issue.key, issue.params || {})),
)

watch(
  () => session.messages.value.length,
  async () => {
    await nextTick()
    if (chatScrollRef.value) {
      chatScrollRef.value.scrollTop = chatScrollRef.value.scrollHeight
    }
  },
)

onBeforeUnmount(() => {
  session.cancelPending()
})

const FIELD_LABEL_KEYS: Record<string, string> = {
  rule_name: 'ruleSystem',
  gm_title: 'ruleFieldHostTitle',
  dice_system: 'ruleFieldDiceMechanic',
  hp_formula: 'creatorRuleHpFormula',
  attribute_points: 'creatorRulePointPool',
  max_check_dc: 'creatorRuleMaxDc',
  combat_model: 'creatorRuleCombatModel',
  currency: 'ruleFieldCurrency',
  currency_system: 'ruleFieldCurrency',
  description: 'description',
  gm_prompt_appendix: 'ruleFieldSystemPrompt',
}

function formatDiffBadge(item: RuleDraftDiffItem): string {
  const prefix = item.op === 'added' ? '+' : item.op === 'removed' ? '-' : '~'
  if (item.kind === 'attribute') return `${prefix} ${t('ruleAiDiffAttr')}: ${item.label}`
  if (item.kind === 'special_stat') return `${prefix} ${t('ruleAiDiffResource')}: ${item.label}`
  if (item.kind === 'skill') return `${prefix} ${t('ruleAiDiffSkill')}: ${item.label}`
  const mappedKey = FIELD_LABEL_KEYS[item.key]
  const fieldName = mappedKey ? t(mappedKey) : item.label
  return `${prefix} ${fieldName}`
}

async function handleSend() {
  const text = promptInput.value.trim()
  if (!text || !session.canSend.value) return
  const expectedEditing = session.editingRuleId.value
  const expectedSource = session.sourceRuleId.value
  promptInput.value = ''
  const ok = await session.sendInstruction(text, locale.value)
  if (!ok && props.open && !promptInput.value
    && session.editingRuleId.value === expectedEditing
    && session.sourceRuleId.value === expectedSource) {
    promptInput.value = text
  }
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    void handleSend()
  }
}

async function handleSave() {
  const savedId = await session.persistDraft()
  if (!savedId) {
    if (session.lastError.value) toast.error(session.lastError.value)
    return
  }
  toast.success(t('saved'))
  emit('saved', savedId)
  emit('close')
}
</script>

<template>
  <DfModal
    :open="open"
    :title="session.editingRuleId.value ? t('ruleAiRefineModalTitle') : t('ruleAiStudioModalTitle')"
    :subtitle="t('ruleAiStudioSubtitle')"
    width="max-w-5xl"
    @close="emit('close')"
  >
    <div class="space-y-3">
      <!-- Mobile Pane Switcher -->
      <div class="lg:hidden">
        <DfTabs v-model="mobilePane" :items="mobileTabs" size="xs" class="w-full" />
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)] gap-4 h-[64vh] min-h-[420px]">
        <!-- Left Column: Multi-turn Conversation -->
        <section
          class="flex flex-col min-h-0 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-3 gap-2.5"
          :class="mobilePane === 'preview' ? 'hidden lg:flex' : 'flex'"
          data-testid="rule-ai-chat-pane"
        >
          <div class="shrink-0 flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]">
            <div v-if="!session.editingRuleId.value" class="flex items-center gap-2 min-w-0 flex-1">
              <span class="text-[11px] text-[var(--text-muted)] shrink-0">{{ t('ruleAiMasterRuleLabel') }}</span>
              <DfSelect
                v-model="session.sourceRuleId.value"
                size="xs"
                class="min-w-[150px] max-w-[220px]"
                :disabled="session.hasDraft.value || session.sending.value"
                :aria-label="t('ruleAiMasterRuleLabel')"
              >
                <option v-for="r in allRules" :key="r.rule_id" :value="r.rule_id">
                  {{ resolveRuleTitle(r, locale) }}
                </option>
              </DfSelect>
            </div>
            <div v-else class="flex items-center gap-1.5 text-xs font-medium text-[var(--accent-strong)]">
              <Sparkles class="h-3.5 w-3.5" />
              <span>{{ t('ruleAiRefiningExisting') }}</span>
            </div>

            <div v-if="session.versions.value.length" class="flex items-center gap-1 shrink-0">
              <DfBadge variant="neutral">v{{ session.versionCursor.value + 1 }}/{{ session.versions.value.length }}</DfBadge>
              <DfButton
                size="xs"
                variant="ghost"
                :disabled="!session.canUndo.value"
                :aria-label="t('ruleAiUndo')"
                data-testid="rule-ai-undo"
                @click="session.undo()"
              >
                <Undo2 class="h-3.5 w-3.5" />
              </DfButton>
              <DfButton
                size="xs"
                variant="ghost"
                :disabled="!session.canRedo.value"
                :aria-label="t('ruleAiRedo')"
                data-testid="rule-ai-redo"
                @click="session.redo()"
              >
                <Redo2 class="h-3.5 w-3.5" />
              </DfButton>
            </div>
          </div>

          <!-- Conversation History -->
          <div ref="chatScrollRef" class="flex-1 min-h-0 overflow-y-auto space-y-2.5 pr-1 text-xs">
            <div v-if="!session.messages.value.length" class="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/50 p-3.5 space-y-2.5">
              <p class="text-[var(--text-secondary)] leading-relaxed">
                {{ session.hasDraft.value ? t('ruleAiRefineWelcome') : t('ruleAiCreateWelcome') }}
              </p>
              <div class="flex flex-wrap gap-1.5">
                <button
                  v-for="chip in (session.hasDraft.value ? refineChips : starterChips)"
                  :key="chip"
                  type="button"
                  class="px-2.5 py-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer transition-colors"
                  @click="promptInput = chip"
                >
                  {{ chip }}
                </button>
              </div>
            </div>

            <div
              v-for="msg in session.messages.value"
              :key="msg.id"
              class="rounded-xl border p-2.5 space-y-2"
              :class="msg.role === 'user'
                ? 'border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/30 ml-6'
                : msg.error
                  ? 'border-[var(--danger)]/50 bg-[var(--danger-soft)]/50 mr-4'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 mr-4'"
            >
              <p class="text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ msg.content }}</p>

              <!-- Deterministic Diff Badges (shown for refinement turns; Turn 1 shows compact creation pill) -->
              <div v-if="msg.changes?.length && (msg.versionIndex === undefined || msg.versionIndex > 0)" class="flex flex-wrap gap-1" data-testid="rule-ai-diff-badges">
                <DfBadge
                  v-for="(item, idx) in msg.changes.slice(0, 8)"
                  :key="`${item.kind}-${item.key}-${idx}`"
                  :variant="item.op === 'added' ? 'success' : item.op === 'removed' ? 'danger' : 'info'"
                >
                  {{ formatDiffBadge(item) }}
                </DfBadge>
                <DfBadge v-if="msg.changes.length > 8" variant="neutral">+{{ msg.changes.length - 8 }}</DfBadge>
              </div>
              <div v-else-if="msg.versionIndex === 0 && msg.changes?.length" class="flex flex-wrap gap-1">
                <DfBadge variant="accent">{{ t('ruleAiInitialDraftBadge') }}</DfBadge>
              </div>

              <div v-if="msg.versionIndex !== undefined && msg.versionIndex < session.versions.value.length && msg.versionIndex !== session.versionCursor.value" class="flex justify-end">
                <DfButton size="xs" variant="ghost" @click="session.jumpToVersion(msg.versionIndex!)">
                  <History class="h-3 w-3" /><span>{{ t('ruleAiRestoreVersion', { v: msg.versionIndex + 1 }) }}</span>
                </DfButton>
              </div>
            </div>
          </div>

          <DfAlert v-if="session.lastError.value" variant="danger">{{ session.lastError.value }}</DfAlert>
          <DfButton
            v-if="initialRule && !session.hasDraft.value && !session.loadingExisting.value"
            size="sm"
            variant="outline"
            data-testid="rule-ai-retry-detail"
            @click="session.resetForExistingRule(initialRule, locale)"
          >{{ t('retry') }}</DfButton>

          <!-- Quick Follow-up Chips after Turn 1 -->
          <div v-if="session.messages.value.length && session.hasDraft.value" class="shrink-0 flex flex-wrap gap-1">
            <button
              v-for="chip in refineChips"
              :key="chip"
              type="button"
              class="px-2 py-0.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 text-[10.5px] text-[var(--text-muted)] hover:text-[var(--accent-strong)] hover:border-[var(--accent-border)] cursor-pointer"
              @click="promptInput = chip"
            >
              {{ chip }}
            </button>
          </div>

          <!-- Input Composer -->
          <div class="shrink-0 flex items-end gap-2 pt-1">
            <DfTextarea
              v-model="promptInput"
              rows="2"
              class="flex-1 p-2.5 text-xs"
              :disabled="!session.canSend.value"
              :placeholder="session.hasDraft.value ? t('ruleAiRefinePlaceholder') : t('ruleAiCreatePlaceholder')"
              data-testid="rule-ai-prompt-input"
              @keydown="onKeydown"
            />
            <DfButton
              size="sm"
              variant="primary"
              :loading="session.sending.value"
              :disabled="!promptInput.trim() || !session.canSend.value"
              data-testid="rule-ai-send-btn"
              @click="handleSend"
            >
              <Send class="h-3.5 w-3.5" />
              <span>{{ session.hasDraft.value ? t('ruleAiRefineSend') : t('ruleAiGenerateSend') }}</span>
            </DfButton>
          </div>
        </section>

        <!-- Right Column: Live Draft Preview + Simulator + Quick Edit -->
        <section
          class="flex flex-col min-h-0 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 p-3"
          :class="mobilePane === 'chat' ? 'hidden lg:flex' : 'flex'"
        >
          <RuleAiDraftPreview
            :draft="session.currentDraft.value"
            :supported-dice-systems="session.supportedDiceSystems.value"
            :capabilities="session.capabilities.value"
            :validation-errors="formattedValidationErrors"
            @update-draft="session.updateCurrentDraftManually($event)"
            @commit-draft="session.commitManualVersion($event)"
          />
        </section>
      </div>
    </div>

    <template #footer>
      <div class="flex flex-wrap items-center justify-between gap-2 w-full">
        <span class="text-[11px] text-[var(--text-muted)]">
          {{ session.hasDraft.value ? t('ruleAiDraftUnsavedHint') : t('ruleAiDraftNotReadyHint') }}
        </span>
        <div class="flex items-center gap-2">
          <DfButton size="sm" variant="ghost" :disabled="session.saving.value" @click="emit('close')">
            {{ t('cancel') }}
          </DfButton>
          <DfButton
            size="sm"
            variant="primary"
            :loading="session.saving.value"
            :disabled="!session.canSave.value"
            data-testid="rule-ai-save-btn"
            @click="handleSave"
          >
            <Save class="h-3.5 w-3.5" />
            <span>{{ session.editingRuleId.value ? t('ruleAiSaveUpdateBtn') : t('ruleAiSaveNewBtn') }}</span>
          </DfButton>
        </div>
      </div>
    </template>
  </DfModal>
</template>
