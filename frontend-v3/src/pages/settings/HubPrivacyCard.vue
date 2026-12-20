<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const { locale, t } = useAppLocale()
const toast = useToastStore()

const hubPrefs = ref<{
  available?: boolean
  choice_made?: boolean
  telemetry_enabled?: boolean
  identity_created?: boolean
} | null>(null)
const busy = ref(false)

async function refresh() {
  busy.value = true
  try {
    hubPrefs.value = await configApi.hubPreferences(locale.value)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function toggleTelemetry(enabled: boolean) {
  busy.value = true
  try {
    hubPrefs.value = await configApi.updateHubPreferences({
      telemetry_enabled: enabled,
      lang: locale.value,
    })
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function clearIdentity() {
  const ok = await toast.confirm({
    title: t('hubClearIdentityTitle'),
    content: t('hubClearIdentityConfirm'),
    danger: true,
  })
  if (!ok) return
  busy.value = true
  try {
    await configApi.resetHubIdentity()
    toast.success(t('hubIdentityCleared'))
    hubPrefs.value = await configApi.hubPreferences(locale.value).catch(() => null)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

onMounted(() => { void refresh() })
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
    <header class="px-4 py-3 flex items-center justify-between gap-2">
      <div>
        <h3 class="text-sm font-semibold">{{ t('hubPrivacyTitle') }}</h3>
        <p class="text-xs text-[var(--text-muted)]">{{ t('hubTelemetryChoiceSummary') }}</p>
      </div>
      <DfButton size="xs" variant="outline" :loading="busy" @click="refresh">
        <RefreshCw class="h-3 w-3" />
        <span>{{ t('refresh') }}</span>
      </DfButton>
    </header>
    <div class="px-4 py-3 flex items-center justify-between gap-4">
      <div>
        <strong class="block text-[13px] font-medium text-[var(--text-primary)]">{{ t('hubTelemetryChoiceTitle') }}</strong>
        <small class="text-xs text-[var(--text-muted)]">
          {{ hubPrefs?.choice_made ? t('hubChoiceRecorded') : t('hubChoiceNotRecorded') }}
        </small>
      </div>
      <div class="flex items-center gap-2 shrink-0">
        <DfSwitch
          :model-value="Boolean(hubPrefs?.telemetry_enabled)"
          :disabled="busy || hubPrefs?.available === false"
          @update:model-value="toggleTelemetry"
        />
        <span class="text-xs text-[var(--text-secondary)]">
          {{ hubPrefs?.telemetry_enabled ? t('enabled') : t('disabled') }}
        </span>
      </div>
    </div>
    <div class="px-4 py-3 flex items-center justify-between gap-4">
      <div>
        <strong class="block text-[13px] font-medium text-[var(--text-primary)]">{{ t('hubInstallationIdentity') }}</strong>
        <small class="text-xs text-[var(--text-muted)]">
          {{ hubPrefs?.identity_created ? t('hubIdentityExists') : t('hubIdentityNotCreated') }}
        </small>
      </div>
      <DfButton
        size="xs"
        variant="danger"
        :disabled="!hubPrefs?.identity_created"
        :loading="busy"
        @click="clearIdentity"
      >
        {{ t('hubClearIdentity') }}
      </DfButton>
    </div>
  </section>
</template>
