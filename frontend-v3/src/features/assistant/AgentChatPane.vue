<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { FileUp, Mic, Send, Square } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import AgentMessageItem, { type AgentUiMessage } from './AgentMessageItem.vue'
import type { SafeAgentNavigation } from './agentNavigation'
import type { AgentTaskState } from './api'
import { useAppLocale } from '@/lib/i18n'

export interface AgentVoiceState {
  recording: boolean
  transcribing: boolean
  interim: string
  engine: 'server' | 'browser' | 'none'
}

const props = defineProps<{
  messages: AgentUiMessage[]
  sending: boolean
  speakingId: string
  taskState: AgentTaskState | null
  queuedSteerCount?: number
  actionBusy: boolean
  voice: AgentVoiceState
}>()

const draft = defineModel<string>('draft', { required: true })

const emit = defineEmits<{
  retry: []
  navigate: [nav: SafeAgentNavigation]
  toggleSpeak: [msg: AgentUiMessage]
  send: [prompt?: string]
  stop: []
  attach: [event: Event]
  toggleVoice: []
  continueTask: []
}>()

const { t } = useAppLocale()

const listEl = ref<HTMLElement | null>(null)
const attachInput = ref<HTMLInputElement | null>(null)

async function scrollToBottom() {
  await nextTick()
  if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight
}

defineExpose({ scrollToBottom })
</script>

<template>
  <div class="flex-1 min-w-0 flex flex-col min-h-0">
    <div ref="listEl" class="flex-1 min-h-0 overflow-y-auto p-3.5 space-y-3">
      <div v-if="!props.messages.length" class="py-6 space-y-4">
        <p class="text-xs text-center text-[var(--text-secondary)] leading-relaxed max-w-sm mx-auto">{{ t('aiAssistantGreeting') }}</p>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <button
            v-for="prompt in [t('agentQuickCreate'), t('agentQuickSetup'), t('agentQuickLore'), t('agentQuickRules')]"
            :key="prompt"
            type="button"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 hover:border-[var(--accent-border)] px-3 py-2.5 text-left text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
            @click="emit('send', prompt)"
          >
            {{ prompt }}
          </button>
        </div>
      </div>

      <AgentMessageItem
        v-for="(m, idx) in props.messages"
        :key="m.id"
        :message="m"
        :is-last="idx === props.messages.length - 1"
        :sending="props.sending"
        :speaking="props.speakingId === m.id"
        @retry="emit('retry')"
        @navigate="emit('navigate', $event)"
        @toggle-speak="emit('toggleSpeak', $event)"
      />

      <div
        v-if="props.taskState?.status === 'budget_reached' && !props.sending"
        class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 flex items-center justify-between gap-2 text-xs"
      >
        <span class="text-[var(--warning)]">{{ t('agentBudgetReachedHint') }}</span>
        <DfButton size="xs" variant="primary" :disabled="props.actionBusy" @click="emit('continueTask')">
          {{ t('agentContinueTask') }}
        </DfButton>
      </div>
    </div>

    <footer class="p-3 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 space-y-2 shrink-0">
      <div
        v-if="props.sending && (props.queuedSteerCount || 0) > 0"
        class="rounded-lg border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/45 px-2.5 py-1 text-[11px] text-[var(--accent-strong)] flex items-center justify-between gap-2"
      >
        <span>{{ t('agentQueuedFollowupBadge', { count: props.queuedSteerCount }) }}</span>
      </div>
      <input ref="attachInput" type="file" accept=".txt,.md,.json,.csv,.log" class="hidden" @change="emit('attach', $event)" />
      <div class="flex flex-col sm:flex-row sm:items-end gap-2 sm:gap-1.5">
        <textarea
          v-model="draft"
          rows="2"
          :placeholder="props.voice.transcribing ? t('asrTranscribing') : props.voice.recording ? (props.voice.interim || t('voiceListening')) : props.sending ? t('agentSteeringPlaceholder') : t('aiAssistantPlaceholder')"
          class="order-1 sm:order-2 w-full sm:flex-1 min-w-0 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 text-[16px] sm:text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)] resize-none"
          @keydown.enter.exact.prevent="emit('send')"
        />
        <div class="order-2 sm:order-1 flex items-center justify-between sm:justify-start gap-1.5 shrink-0 sm:contents">
          <div class="flex items-center gap-1.5 sm:order-1 shrink-0">
            <button
              type="button"
              class="h-9 w-9 shrink-0 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center text-[var(--text-secondary)] hover:text-[var(--accent-strong)] cursor-pointer"
              :title="t('agentAttachServerFile')"
              @click="attachInput?.click()"
            >
              <FileUp class="h-4 w-4" />
            </button>
            <button
              type="button"
              class="h-9 w-9 shrink-0 rounded-xl border grid place-items-center cursor-pointer disabled:opacity-45"
              :disabled="props.voice.engine === 'none' || props.voice.transcribing"
              :class="props.voice.recording
                ? 'border-[var(--danger)] bg-[var(--danger-soft)] text-[var(--danger)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--accent-strong)]'"
              :title="props.voice.recording ? t('voiceInputStop') : t('voiceInputStart')"
              @click="emit('toggleVoice')"
            >
              <Square v-if="props.voice.recording" class="h-3.5 w-3.5" />
              <Mic v-else class="h-4 w-4" />
            </button>
          </div>
          <div class="flex items-center gap-1.5 sm:order-3 shrink-0">
            <DfButton
              v-if="props.sending && draft.trim()"
              size="icon"
              variant="accent-soft"
              :title="t('agentSteerSend')"
              :aria-label="t('agentSteerSend')"
              @click="emit('send')"
            >
              <Send class="h-4 w-4" />
            </DfButton>
            <DfButton v-if="props.sending" size="icon" variant="danger" :title="t('agentStopAction')" @click="emit('stop')">
              <Square class="h-3.5 w-3.5" />
            </DfButton>
            <DfButton v-else size="icon" variant="primary" :disabled="!draft.trim()" :title="t('send')" :aria-label="t('send')" @click="emit('send')">
              <Send class="h-4 w-4" />
            </DfButton>
          </div>
        </div>
      </div>
    </footer>
  </div>
</template>
