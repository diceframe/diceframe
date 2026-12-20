<script setup lang="ts">
import { computed, ref } from 'vue'
import { ShieldCheck } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { AgentAuthorization, AgentAuthorizationMode, AgentContextPayload, AgentTaskState } from './api'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  authorization: AgentAuthorization | null
  task: AgentTaskState | null
  context: AgentContextPayload
  busy?: boolean
}>(), {
  busy: false,
})

const emit = defineEmits<{
  authorize: [payload: { mode: AgentAuthorizationMode; scope: Record<string, string>; max_steps: number }]
  continueTask: []
}>()

const { locale, t } = useAppLocale()

const scopeMode = ref<'current' | 'all'>('current')
const maxSteps = ref(32)
const STEP_OPTIONS = [8, 16, 32, 48, 64] as const

const currentScope = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {}
  if (props.context.game_key) out.game_key = props.context.game_key
  if (props.context.world_id) out.world_id = props.context.world_id
  if (props.context.book_id) out.book_id = props.context.book_id
  if (props.context.adventure_id) out.adventure_id = props.context.adventure_id
  if (props.context.project_id) out.project_id = props.context.project_id
  return out
})

const hasCurrentScope = computed(() => Object.keys(currentScope.value).length > 0)
const effectiveScope = computed(() => (scopeMode.value === 'all' ? {} : currentScope.value))
const grantDisabled = computed(() => props.busy || (scopeMode.value === 'current' && !hasCurrentScope.value))

const expiresLabel = computed(() => {
  if (!props.authorization?.expires_at) return ''
  try {
    return new Date(props.authorization.expires_at * 1000).toLocaleTimeString(locale.value, {
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return ''
  }
})

function choose(mode: AgentAuthorizationMode) {
  if (props.busy) return
  if (mode !== 'suggest' && scopeMode.value === 'current' && !hasCurrentScope.value) return
  emit('authorize', {
    mode,
    scope: effectiveScope.value,
    max_steps: maxSteps.value,
  })
}
</script>

<template>
  <div class="space-y-2.5 text-xs">
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2.5">
      <div class="flex items-center justify-between gap-2">
        <strong class="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-[var(--text-primary)]">
          <ShieldCheck class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('agentAuthStepsLabel') }}: {{ authorization?.remaining_steps ?? maxSteps }}</span>
        </strong>
        <button
          v-if="authorization && authorization.mode !== 'suggest'"
          type="button"
          class="text-[10.5px] text-[var(--danger)] hover:underline cursor-pointer"
          :disabled="busy"
          @click="choose('suggest')"
        >
          {{ t('agentAuthRevoke') }}
        </button>
      </div>

      <!-- Scope Radio Controls -->
      <div class="flex flex-wrap items-center gap-3 text-[11px] text-[var(--text-secondary)]">
        <label class="inline-flex items-center gap-1 cursor-pointer">
          <input
            v-model="scopeMode"
            type="radio"
            value="current"
            :disabled="busy || !hasCurrentScope"
            class="accent-[var(--accent)]"
          />
          <span>{{ t('agentAuthScopeCurrent') }}</span>
        </label>
        <label class="inline-flex items-center gap-1 cursor-pointer">
          <input
            v-model="scopeMode"
            type="radio"
            value="all"
            :disabled="busy"
            class="accent-[var(--accent)]"
          />
          <span>{{ t('agentAuthScopeAll') }}</span>
        </label>
      </div>

      <!-- Step Budget Selector -->
      <div class="flex items-center justify-between gap-2">
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('agentAuthStepBudget') }}</span>
        <DfSelect
          :model-value="maxSteps"
          size="xs"
          class="w-20"
          :disabled="busy"
          @update:model-value="maxSteps = Number($event) || 32"
        >
          <option v-for="step in STEP_OPTIONS" :key="step" :value="step">{{ step }}</option>
        </DfSelect>
      </div>

      <!-- 3-Tier Mode Buttons -->
      <div class="grid grid-cols-3 gap-1">
        <button
          v-for="m in ([
            { id: 'suggest', label: t('agentAuthModeSuggest'), disabled: busy },
            { id: 'routine', label: t('agentAuthModeRoutine'), disabled: grantDisabled },
            { id: 'task', label: t('agentAuthModeTask'), disabled: grantDisabled },
          ] as const)"
          :key="m.id"
          type="button"
          :disabled="m.disabled"
          class="h-7 rounded-lg border text-[10.5px] font-medium cursor-pointer transition-colors disabled:opacity-45 disabled:cursor-not-allowed"
          :class="(authorization?.mode || 'suggest') === m.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
          @click="choose(m.id)"
        >
          {{ m.label }}
        </button>
      </div>

      <p v-if="authorization && expiresLabel" class="text-[10.5px] text-[var(--text-muted)]">
        {{ authorization.remaining_steps }}/{{ authorization.max_steps }} · {{ t('agentAuthExpiresAt', { time: expiresLabel }) }}
      </p>
    </div>

    <!-- Live Task Progress & Budget Reached Continue -->
    <div v-if="task" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1.5">
      <div class="flex items-center justify-between text-[11px]">
        <span class="font-semibold text-[var(--text-primary)]">{{ t('agentTaskProgress') }}</span>
        <span class="font-mono text-[var(--accent-strong)]">{{ task.completed_steps }} / {{ task.total_steps || '—' }}</span>
      </div>
      <div v-if="task.token_budget" class="text-[10.5px] font-mono text-[var(--text-muted)]">
        {{ t('tokenUsage') }}: {{ task.usage_complete === false ? `≥${task.used_tokens || 0}` : (task.used_tokens || 0) }} / {{ task.token_budget }}
      </div>
      <p v-if="task.error" class="text-[11px] text-[var(--danger)]">{{ task.error }}</p>
      <div v-if="task.status === 'budget_reached'" class="pt-1.5 border-t border-[var(--border-subtle)] space-y-1.5">
        <p class="text-[11px] text-[var(--warning)]">{{ t('agentBudgetReachedHint') }}</p>
        <DfButton size="xs" variant="primary" :disabled="busy" @click="emit('continueTask')">
          {{ t('agentContinueTask') }}
        </DfButton>
      </div>
    </div>
  </div>
</template>
