<script setup lang="ts">
import { CheckCircle2, ChevronRight, Compass, RefreshCw, Square, Volume2, Wrench } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import AgentExecutionSummary from './AgentExecutionSummary.vue'
import type { AgentSourceCitation } from './api'
import type { SafeAgentNavigation } from './agentNavigation'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'

export interface ToolTraceItem {
  id: string
  tool: string
  status: 'running' | 'done' | 'error'
  summary?: string
  result?: unknown
}

export interface AgentUiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  tools?: ToolTraceItem[]
  sources?: AgentSourceCitation[]
  navigateTo?: SafeAgentNavigation
  error?: string
  stopped?: boolean
}

defineProps<{
  message: AgentUiMessage
  isLast: boolean
  sending: boolean
  speaking: boolean
}>()

const emit = defineEmits<{
  retry: []
  navigate: [nav: SafeAgentNavigation]
  toggleSpeak: [msg: AgentUiMessage]
}>()

const { t } = useAppLocale()
</script>

<template>
  <div
    class="flex flex-col gap-1.5"
    :class="message.role === 'user' ? 'items-end' : 'items-start'"
  >
    <div v-if="message.tools?.length" class="flex flex-wrap gap-1.5 max-w-[92%]">
      <details
        v-for="tc in message.tools"
        :key="tc.id"
        class="rounded-lg border px-2 py-1 text-[11px]"
        :class="tc.status === 'error'
          ? 'border-[var(--danger)]/40 bg-[var(--danger-soft)] text-[var(--danger)]'
          : tc.status === 'done'
            ? 'border-[var(--accent-border)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'
            : 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'"
      >
        <summary class="inline-flex items-center gap-1 cursor-pointer select-none">
          <Wrench class="h-3 w-3 shrink-0" />
          <span class="font-medium">{{ tc.tool }}</span>
          <CheckCircle2 v-if="tc.status === 'done'" class="h-3 w-3 text-[var(--success)]" />
        </summary>
        <div v-if="tc.result" class="mt-1.5">
          <AgentExecutionSummary :result="tc.result" />
        </div>
        <p v-else-if="tc.summary" class="mt-1 text-[10.5px] text-[var(--text-muted)]">{{ tc.summary }}</p>
      </details>
    </div>

    <div
      class="max-w-[90%] rounded-2xl px-3.5 py-2.5 text-[13px] leading-relaxed"
      :class="message.role === 'user'
        ? 'bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--text-primary)]'
        : 'bg-[var(--bg-surface-2)]/90 border border-[var(--border-subtle)] text-[var(--text-primary)]'"
    >
      <div v-if="message.role === 'assistant'" class="df-prose text-[13px]" v-html="renderMarkdown(message.content || '…')" />
      <p v-else class="whitespace-pre-wrap">{{ message.content }}</p>

      <div
        v-if="message.role === 'assistant' && (message.error || message.stopped) && isLast"
        class="mt-2 pt-1.5 border-t border-[var(--border-subtle)]/70 flex items-center justify-between gap-2 text-[11px] text-[var(--danger)]"
      >
        <span>{{ message.error || t('assistantStopped') }}</span>
        <DfButton size="xs" variant="outline" :disabled="sending" @click="emit('retry')">
          <RefreshCw class="h-3 w-3" />
          <span>{{ t('assistantRetry') }}</span>
        </DfButton>
      </div>

      <div
        v-if="message.role === 'assistant' && (message.content || message.navigateTo || message.sources?.length)"
        class="mt-2 pt-1.5 border-t border-[var(--border-subtle)]/70 flex flex-wrap items-center justify-between gap-2 text-[11px]"
      >
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            v-if="message.navigateTo"
            type="button"
            class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium cursor-pointer"
            @click="emit('navigate', message.navigateTo!)"
          >
            <Compass class="h-3 w-3" />
            <span>{{ t('agentNavigateAction') }}</span>
            <ChevronRight class="h-3 w-3" />
          </button>
          <details v-if="message.sources?.length" class="text-[var(--text-muted)]">
            <summary class="cursor-pointer">{{ t('agentSourcesTitle') }} ({{ message.sources.length }})</summary>
            <ul class="mt-1 space-y-0.5 text-[10.5px]">
              <li v-for="(s, sidx) in message.sources" :key="sidx">{{ s.source }} · {{ s.heading }}</li>
            </ul>
          </details>
        </div>
        <button
          v-if="message.content"
          type="button"
          class="h-6 w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer"
          :title="speaking ? t('stopSpeaking') : t('speakPassage')"
          @click="emit('toggleSpeak', message)"
        >
          <Square v-if="speaking" class="h-3 w-3" />
          <Volume2 v-else class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  </div>
</template>
