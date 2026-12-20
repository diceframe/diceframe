<script setup lang="ts">
import { computed, ref } from 'vue'
import { AlertCircle, CheckCircle2, Link2, Plus, RefreshCw, Sparkles, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

const DISMISS_KEY = 'diceframe:onboarding:checklist-ready:v1'

const props = defineProps<{
  settingsLoaded: boolean
  settingsLoading: boolean
  settingsError: string
  hasConfiguredProvider: boolean
  hasGames: boolean
}>()

const emit = defineEmits<{
  retry: []
  create: []
  join: []
}>()

const { t } = useAppLocale()
const dismissed = ref(false)
try {
  dismissed.value = localStorage.getItem(DISMISS_KEY) === '1'
} catch { /* ignore */ }

function dismiss() {
  dismissed.value = true
  try { localStorage.setItem(DISMISS_KEY, '1') } catch { /* ignore */ }
}

const showGuidedChecklist = computed(
  () => !props.settingsError && props.settingsLoaded && !props.settingsLoading && props.hasConfiguredProvider && !props.hasGames && !dismissed.value,
)
</script>

<template>
  <!-- Settings Load Error Recovery Banner -->
  <div
    v-if="settingsError"
    role="alert"
    data-testid="setup-checklist-error"
    class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_38%,transparent)] bg-[var(--danger-soft)] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs text-[var(--danger)]"
  >
    <div class="flex items-center gap-2 min-w-0">
      <AlertCircle class="h-4 w-4 shrink-0" />
      <span class="truncate">{{ t('setupChecklistError') }} · {{ settingsError }}</span>
    </div>
    <DfButton size="xs" variant="outline" data-testid="setup-checklist-retry" @click="emit('retry')">
      <RefreshCw class="h-3.5 w-3.5" />
      <span>{{ t('retry') }}</span>
    </DfButton>
  </div>

  <!-- Guided Onboarding Checklist (AI Configured + 0 Saves) -->
  <section
    v-else-if="showGuidedChecklist"
    data-testid="setup-checklist-banner"
    class="rounded-2xl border border-[var(--accent-border)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-3.5 shadow-sm"
  >
    <div class="flex items-start justify-between gap-3">
      <div class="space-y-1">
        <h2 class="text-sm font-bold text-[var(--text-primary)] inline-flex items-center gap-1.5">
          <Sparkles class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('setupChecklistTitle') }}</span>
        </h2>
        <p class="text-xs text-[var(--text-secondary)]">{{ t('setupChecklistSubtitle') }}</p>
      </div>
      <button
        type="button"
        class="inline-flex items-center gap-1 h-7 px-2 rounded-lg text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer shrink-0"
        @click="dismiss"
      >
        <X class="h-3.5 w-3.5" />
        <span>{{ t('setupChecklistDismiss') }}</span>
      </button>
    </div>

    <div class="grid grid-cols-1 md:grid-cols-2 gap-2.5">
      <div class="rounded-xl border border-[color-mix(in_srgb,var(--success)_35%,transparent)] bg-[var(--success-soft)]/50 px-3.5 py-2.5 flex items-center gap-2.5 text-xs">
        <CheckCircle2 class="h-4 w-4 text-[var(--success)] shrink-0" />
        <span class="font-medium text-[var(--text-primary)]">{{ t('setupChecklistStepAi') }}</span>
      </div>
      <div class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span class="font-semibold text-[var(--text-primary)]">{{ t('setupChecklistStepGame') }}</span>
        <div class="flex items-center gap-1.5 shrink-0">
          <DfButton size="xs" variant="primary" data-testid="setup-checklist-create" @click="emit('create')">
            <Plus class="h-3.5 w-3.5" />
            <span>{{ t('createNewGame') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" data-testid="setup-checklist-join" @click="emit('join')">
            <Link2 class="h-3.5 w-3.5" />
            <span>{{ t('joinFriend') }}</span>
          </DfButton>
        </div>
      </div>
    </div>
  </section>
</template>
