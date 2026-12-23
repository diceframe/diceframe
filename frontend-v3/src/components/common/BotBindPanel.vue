<script setup lang="ts">
import { onMounted, watch } from 'vue'
import { Bot, Copy, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { useBotBinding } from '@/composables/useBotBinding'

const props = withDefaults(defineProps<{
  gameKey: string
  autoGenerate?: boolean
}>(), { autoGenerate: false })

const { t } = useAppLocale()
const toast = useToastStore()
const {
  adapter, state, groupId, command, loading, error,
  generateCommand, initialize,
} = useBotBinding(() => props.gameKey)

async function copyCommand() {
  if (await copyToClipboard(command.value)) toast.success(t('botBindCopied'))
  else toast.error(t('botBindFailed'))
}

async function generateAndCopy(rotate: boolean) {
  if (!(await generateCommand(rotate))) {
    toast.error(t('botBindFailed'))
    return
  }
  await copyCommand()
}

onMounted(() => { void initialize(props.autoGenerate) })
watch(() => props.gameKey, (key, old) => {
  if (key && key !== old) void initialize(props.autoGenerate)
})
</script>

<template>
  <div class="space-y-3 text-xs">
    <div class="flex flex-wrap items-center gap-2">
      <span class="inline-flex items-center gap-1 font-semibold text-[var(--text-primary)]">
        <Bot class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('botBindAdapterLabel') }}
      </span>
      <span
        class="px-2 py-0.5 rounded-full border text-[11px]"
        :class="adapter?.ready
          ? 'border-[var(--success)]/40 bg-[var(--success-soft)] text-[var(--success)]'
          : 'border-[var(--warning)]/40 bg-[var(--warning-soft)] text-[var(--warning)]'"
      >
        {{ adapter?.ready
          ? t('botBindAdapterReady', { name: adapter?.name || 'QQ' })
          : adapter?.installed ? t('botBindAdapterStopped') : t('botBindAdapterMissing') }}
      </span>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <span class="font-semibold text-[var(--text-primary)]">{{ t('botBindStatusLabel') }}</span>
      <span
        class="px-2 py-0.5 rounded-full border text-[11px]"
        :class="state === 'bound'
          ? 'border-[var(--success)]/40 bg-[var(--success-soft)] text-[var(--success)]'
          : state === 'pending'
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
      >
        {{ state === 'bound' ? t('botBindStatusBound') : state === 'pending' ? t('botBindStatusPending') : t('botBindStatusUnbound') }}
      </span>
    </div>

    <div v-if="state === 'bound'" class="rounded-xl border border-[var(--success)]/35 bg-[var(--success-soft)] px-3 py-2.5 leading-relaxed text-[var(--text-primary)]">
      {{ groupId ? t('botBindBoundGroup', { group: groupId }) : t('botBindStatusBound') }}
    </div>
    <template v-else>
      <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('botBindGuide') }}</p>
      <div v-if="command" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-3 flex flex-wrap items-center justify-between gap-2">
        <code class="font-mono text-[11.5px] text-[var(--text-primary)] break-all flex-1 min-w-[180px]">{{ command }}</code>
        <DfButton size="xs" variant="outline" @click="copyCommand">
          <Copy class="h-3.5 w-3.5" /><span>{{ t('copy') }}</span>
        </DfButton>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton size="sm" variant="outline" :loading="loading" @click="generateAndCopy(true)">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ command ? t('botBindRegenerate') : t('botBindGenerate') }}</span>
        </DfButton>
        <span v-if="state === 'pending'" class="text-[11px] text-[var(--text-muted)]">{{ t('botBindPendingHint') }}</span>
      </div>
      <p v-if="!adapter?.ready" class="text-[11px] text-[var(--warning)]">{{ t('botBindAdapterHint') }}</p>
    </template>
    <p v-if="error" class="text-[11px] text-[var(--danger)]">{{ error }}</p>
  </div>
</template>
