<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ExternalLink, ShieldCheck } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'

const emit = defineEmits<{ settled: [] }>()
const { locale, t } = useAppLocale()

const open = ref(false)
const telemetryEnabled = ref(false)
const legalAccepted = ref(false)
const legalDocuments = ref<Record<string, unknown> | null>(null)
const saving = ref(false)
const saveError = ref('')
const expandedSection = ref<'terms' | 'privacy' | ''>('')
let settled = false

function settle() {
  if (settled) return
  settled = true
  emit('settled')
}

function toggleSection(section: 'terms' | 'privacy') {
  expandedSection.value = expandedSection.value === section ? '' : section
}

async function continueStartup() {
  if (!legalAccepted.value || !legalDocuments.value) {
    saveError.value = t('startupLegalRequired')
    return
  }
  saving.value = true
  saveError.value = ''
  try {
    await configApi.updateHubPreferences({
      telemetry_enabled: telemetryEnabled.value,
      legal_acceptance: legalDocuments.value,
      lang: locale.value,
    })
    open.value = false
    settle()
  } catch (error: unknown) {
    saveError.value = errorMessage(error) || t('startupPrivacySaveFailed')
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  try {
    const preferences = await configApi.hubPreferences(locale.value)
    if (preferences.legal_accepted && preferences.choice_made) {
      settle()
      return
    }
    legalDocuments.value = preferences.legal_documents ?? null
    legalAccepted.value = Boolean(preferences.legal_accepted)
    telemetryEnabled.value = preferences.choice_made ? Boolean(preferences.telemetry_enabled) : false
    open.value = true
  } catch {
    settle()
  }
})
</script>

<template>
  <DfModal
    :open="open"
    :title="t('startupPrivacyTitle')"
    :dismissible="false"
    width="560px"
  >
    <div class="space-y-4 text-xs">
      <p class="text-[13px] text-[var(--text-secondary)] leading-relaxed">
        {{ t('startupPrivacyIntro') }}
      </p>

      <div class="flex flex-wrap items-center gap-2 text-[12px] text-[var(--text-muted)]" :aria-label="t('startupLegalDetails')">
        <button
          type="button"
          class="underline underline-offset-4 hover:text-[var(--accent-strong)] cursor-pointer transition-colors"
          @click="toggleSection('terms')"
        >
          {{ t('startupTermsTitle') }}
        </button>
        <span aria-hidden="true">·</span>
        <button
          type="button"
          class="underline underline-offset-4 hover:text-[var(--accent-strong)] cursor-pointer transition-colors"
          @click="toggleSection('privacy')"
        >
          {{ t('startupPrivacyPolicyTitle') }}
        </button>
      </div>

      <section
        v-if="expandedSection === 'terms'"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-3.5 space-y-2"
      >
        <h3 class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('startupTermsTitle') }}</h3>
        <p class="text-[12px] text-[var(--text-muted)] leading-relaxed">{{ t('startupTermsSummary') }}</p>
        <a
          href="/#/legal/terms"
          target="_blank"
          rel="noopener"
          class="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--accent-strong)] underline underline-offset-4"
        >
          <span>{{ t('startupViewFullTerms') }}</span>
          <ExternalLink class="h-3 w-3" />
        </a>
      </section>

      <section
        v-else-if="expandedSection === 'privacy'"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-3.5 space-y-2"
      >
        <h3 class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('startupPrivacyPolicyTitle') }}</h3>
        <p class="text-[12px] text-[var(--text-muted)] leading-relaxed">{{ t('startupPrivacyPolicySummary') }}</p>
        <a
          href="/#/legal/privacy"
          target="_blank"
          rel="noopener"
          class="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--accent-strong)] underline underline-offset-4"
        >
          <span>{{ t('startupViewFullPrivacy') }}</span>
          <ExternalLink class="h-3 w-3" />
        </a>
      </section>

      <label class="flex items-start gap-2.5 pt-1 text-[12.5px] leading-relaxed text-[var(--text-primary)] cursor-pointer select-none">
        <input
          v-model="legalAccepted"
          type="checkbox"
          class="mt-1 h-4 w-4 rounded accent-[var(--accent)] shrink-0 cursor-pointer"
        />
        <span>
          <span>{{ t('startupLegalConsentPrefix') }} </span>
          <a
            href="/#/legal/terms"
            target="_blank"
            rel="noopener"
            class="text-[var(--accent-strong)] underline underline-offset-4"
            @click.stop
          >{{ t('legalTermsTitle') }}</a>
          <span> {{ t('startupLegalConsentMiddle') }} </span>
          <a
            href="/#/legal/privacy"
            target="_blank"
            rel="noopener"
            class="text-[var(--accent-strong)] underline underline-offset-4"
            @click.stop
          >{{ t('legalPrivacyTitle') }}</a>
        </span>
      </label>

      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div class="space-y-1 min-w-0">
          <div class="inline-flex items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]">
            <ShieldCheck class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
            <span>{{ t('hubTelemetryChoiceTitle') }}</span>
          </div>
          <p class="text-[11.5px] text-[var(--text-muted)] leading-relaxed">{{ t('hubTelemetryChoiceSummary') }}</p>
        </div>
        <DfSwitch
          v-model="telemetryEnabled"
          :label="t('hubTelemetryChoiceTitle')"
          class="self-end sm:self-center"
        />
      </div>

      <p
        v-if="saveError"
        role="alert"
        class="rounded-lg border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] px-3 py-2 text-[12px] text-[var(--danger)]"
      >
        {{ saveError }}
      </p>
    </div>

    <template #footer>
      <div class="w-full flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <span class="text-[11.5px] text-[var(--text-muted)] leading-snug">{{ t('startupPrivacyChangeLater') }}</span>
        <DfButton
          variant="primary"
          size="sm"
          :loading="saving"
          :disabled="!legalAccepted"
          data-testid="startup-privacy-continue"
          @click="continueStartup"
        >
          {{ t('startupContinue') }}
        </DfButton>
      </div>
    </template>
  </DfModal>
</template>
