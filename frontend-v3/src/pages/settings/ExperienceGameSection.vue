<script setup lang="ts">
import { ref } from 'vue'
import { RotateCcw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import GmStyleEditor, { type GmStyleValue } from '@/components/common/GmStyleEditor.vue'
import SystemPromptsSection from './SystemPromptsSection.vue'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { resetAssistantGeometry } from '@/features/assistant/useAssistantShell'

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

const saving = ref(false)

function gameDefault(key: string, fallback: unknown) {
  return store.config.game_defaults?.[key] ?? fallback
}

function setGameDefault(key: string, val: unknown) {
  if (!store.config.game_defaults) store.config.game_defaults = {}
  store.config.game_defaults[key] = val
}

function defaultGmStyle(): GmStyleValue | null {
  const raw = store.config.game_defaults?.gm_style_override
  if (!raw || typeof raw !== 'object') return null
  const rec = raw as Record<string, unknown>
  return {
    tone: String(rec.tone || ''),
    verbosity: rec.verbosity === 'brief' || rec.verbosity === 'detailed' ? rec.verbosity : 'normal',
    pace: rec.pace === 'slow' || rec.pace === 'fast' ? rec.pace : 'normal',
    custom_instructions: String(rec.custom_instructions || ''),
  }
}

async function saveGameDefaults(): Promise<boolean> {
  saving.value = true
  try {
    await store.savePatch({
      game_defaults: store.config.game_defaults || {},
      assistant_agent_max_tokens: Number(store.config.assistant_agent_max_tokens || 0),
      assistant_agent_task_max_tokens: Number(store.config.assistant_agent_task_max_tokens || 256000),
    })
    toast.success(t('settingsSaved'))
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    return false
  } finally {
    saving.value = false
  }
}

defineExpose({ saving, save: saveGameDefaults })
</script>

<template>
  <!-- PLAY DEFAULTS & ASSISTANT -->
  <div class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('gameDefaultsTitle') }}</h3>
      </header>
      <div class="p-4 grid grid-cols-1 sm:grid-cols-2 gap-3.5 text-xs">
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('narrativePerspective') }}</span>
          <DfSelect :model-value="String(gameDefault('narrative_perspective', 'auto'))" size="sm" @update:model-value="setGameDefault('narrative_perspective', $event)">
            <option value="auto">{{ t('perspectiveAuto') }}</option>
            <option value="immersive">{{ t('perspectiveImmersive') }}</option>
            <option value="third_person">{{ t('perspectiveThird') }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('storyModeLabel') }}</span>
          <DfSelect :model-value="String(gameDefault('story_mode', 'prose'))" size="sm" @update:model-value="setGameDefault('story_mode', $event)">
            <option value="prose">{{ t('storyModeProse') }}</option>
            <option value="dialogue">{{ t('storyModeDialogue') }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('diceRevealMode') }}</span>
          <DfSelect :model-value="String(gameDefault('dice_reveal_mode', 'auto'))" size="sm" @update:model-value="setGameDefault('dice_reveal_mode', $event)">
            <option value="auto">{{ t('diceRevealAuto') }}</option>
            <option value="click">{{ t('diceRevealClick') }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('advancementModeLabel') }}</span>
          <DfSelect :model-value="String(gameDefault('advancement_mode', 'milestone'))" size="sm" @update:model-value="setGameDefault('advancement_mode', $event)">
            <option value="milestone">{{ t('advancementMilestone') }}</option>
            <option value="xp">{{ t('advancementXp') }}</option>
          </DfSelect>
        </label>
      </div>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <strong class="text-[13px] font-medium">{{ t('quickActionsSuggestions') }}</strong>
        <DfSwitch :model-value="Boolean(gameDefault('quick_actions_enabled', true))" @update:model-value="setGameDefault('quick_actions_enabled', $event)" />
      </div>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <strong class="text-[13px] font-medium">{{ t('pushRoll') }}</strong>
        <DfSwitch :model-value="Boolean(gameDefault('push_enabled', true))" @update:model-value="setGameDefault('push_enabled', $event)" />
      </div>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('pushQuickConfirm') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('pushQuickConfirmHint') }}</small>
        </div>
        <DfSwitch :model-value="Boolean(gameDefault('push_quick_confirm', true))" @update:model-value="setGameDefault('push_quick_confirm', $event)" />
      </div>
      <div class="p-4 space-y-2">
        <strong class="block text-[13px] font-medium">{{ t('gmStyleSectionTitle') }}</strong>
        <GmStyleEditor
          :model-value="defaultGmStyle()"
          allow-inherit
          :inherit-label="t('gmStyleFollowWorld')"
          id-prefix="settings-default-gm-style"
          @update:model-value="setGameDefault('gm_style_override', $event)"
        />
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('assistantAgentTokens') }}</h3>
        <p class="text-xs text-[var(--text-muted)]">{{ t('assistantAgentTokensHint') }}</p>
      </header>
      <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('assistantAgentReplyBudget') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('assistantAgentReplyBudgetHint') }}</small>
        </div>
        <div class="w-full sm:w-36">
          <DfInput type="number" :model-value="Number(store.config.assistant_agent_max_tokens ?? 0)" @update:model-value="store.config.assistant_agent_max_tokens = Number($event) || 0" />
        </div>
      </div>
      <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('assistantAgentTaskBudget') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('assistantAgentTaskBudgetHint') }}</small>
        </div>
        <div class="w-full sm:w-36">
          <DfInput type="number" :model-value="Number(store.config.assistant_agent_task_max_tokens ?? 256000)" @update:model-value="store.config.assistant_agent_task_max_tokens = Number($event) || 0" />
        </div>
      </div>
      <footer class="px-4 py-3 bg-[var(--bg-canvas)]/35 flex justify-end">
        <DfButton size="sm" variant="primary" :loading="saving" @click="saveGameDefaults">{{ t('saveAction') }}</DfButton>
      </footer>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('agentPrefsTitle') }}</h3>
      </header>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('assistantResetPosition') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('assistantResetPositionHint') }}</small>
        </div>
        <DfButton size="sm" data-testid="assistant-reset-position" @click="resetAssistantGeometry">
          <RotateCcw class="h-3.5 w-3.5" />
          <span>{{ t('reset') }}</span>
        </DfButton>
      </div>
    </section>

    <SystemPromptsSection />
  </div>
</template>
