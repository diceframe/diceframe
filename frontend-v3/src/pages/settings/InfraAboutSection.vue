<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Download, Heart, Star, Trash2 } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DfButton from '@/components/ui/DfButton.vue'
import StoreCoverCache from './StoreCoverCache.vue'
import AppUpdateCard from './AppUpdateCard.vue'
import UiBundleCard from './UiBundleCard.vue'
import { systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { formatRuntimeBytes } from './settingsFormat'

const { locale, t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

const officialWebsiteHref = computed(() => (
  locale.value.startsWith('zh')
    ? 'https://diceframe.com'
    : 'https://diceframe.com/en'
))
const officialDocsHref = computed(() => (
  locale.value.startsWith('zh')
    ? 'https://diceframe.com/docs/guide'
    : 'https://diceframe.com/en/docs/guide'
))
const officialDocsLabel = computed(() => (
  locale.value.startsWith('zh')
    ? 'diceframe.com/docs/guide'
    : 'diceframe.com/en/docs/guide'
))
const officialDownloadsHref = computed(() => (
  locale.value.startsWith('zh')
    ? 'https://diceframe.com/#download'
    : 'https://diceframe.com/en#download'
))
const officialDownloadsLabel = computed(() => (
  locale.value.startsWith('zh')
    ? 'diceframe.com/#download'
    : 'diceframe.com/en#download'
))

const runtimeLogs = ref<{ retention_days: number; file_count: number; total_bytes: number } | null>(null)
const busy = ref(false)

async function loadRuntimeLogs() {
  try {
    runtimeLogs.value = await systemApi.runtimeLogs()
  } catch { /* ignore */ }
}

async function saveMaintenanceSettings(): Promise<boolean> {
  busy.value = true
  try {
    await store.savePatch({
      update_channel: store.config.update_channel || 'stable',
      test_timeout_seconds: Number(store.config.test_timeout_seconds || 15),
    })
    toast.success(t('settingsSaved'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false } finally { busy.value = false }
}

async function clearLogs() {
  const ok = await toast.confirm({ title: t('runtimeLogsClearTitle'), content: t('runtimeLogsClearConfirm'), danger: true })
  if (!ok) return
  try {
    await systemApi.clearRuntimeLogs()
    await loadRuntimeLogs()
    toast.success(t('deleted'))
  } catch (err) { toast.error(errorMessage(err)) }
}

async function exportLogs() {
  try {
    const res = await systemApi.exportRuntimeLogs()
    await downloadResponse(res, 'DiceFrame-runtime-logs.zip')
  } catch (err) { toast.error(errorMessage(err)) }
}

defineExpose({ saving: busy, save: saveMaintenanceSettings })

onMounted(() => { void loadRuntimeLogs() })
</script>

<template>
  <!-- ABOUT DICEFRAME + UPDATES + ROLLBACK + LOGS -->
  <div class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-5">
      <header class="flex items-start gap-4">
        <BrandLogo :size="52" :with-text="false" />
        <div class="space-y-1">
          <h3 class="text-[17px] font-bold text-[var(--text-primary)]">{{ t('aboutDiceFrame') }}</h3>
          <p class="text-[13px] text-[var(--text-secondary)] leading-relaxed">{{ t('aboutIntro1') }}</p>
          <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ t('aboutIntro2') }}</p>
        </div>
      </header>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
        <article class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4 space-y-2">
          <h4 class="text-[13px] font-bold text-[var(--text-primary)]">{{ t('whatCanDo') }}</h4>
          <ul class="list-disc pl-4 space-y-1 text-xs text-[var(--text-secondary)]">
            <li>{{ t('aboutFeature1') }}</li>
            <li>{{ t('aboutFeature2') }}</li>
            <li>{{ t('aboutFeature3') }}</li>
            <li>{{ t('aboutFeature4') }}</li>
            <li>{{ t('aboutFeature5') }}</li>
          </ul>
        </article>
        <article class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-4 space-y-2">
          <h4 class="text-[13px] font-bold text-[var(--text-primary)]">{{ t('disclaimer') }}</h4>
          <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ t('disclaimerText') }}</p>
        </article>
      </div>

      <!-- All 8 Original About Links Preserved -->
      <nav class="grid grid-cols-2 sm:grid-cols-4 gap-2">
        <a :href="officialWebsiteHref" target="_blank" rel="noopener" data-testid="about-official-website" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('officialWebsite') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">diceframe.com</strong>
        </a>
        <a :href="officialDocsHref" target="_blank" rel="noopener" data-testid="about-official-docs" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('guideDocs') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">{{ officialDocsLabel }}</strong>
        </a>
        <a href="https://github.com/diceframe/diceframe" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('projectAddress') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">diceframe/diceframe</strong>
        </a>
        <a href="https://github.com/diceframe/diceframe/issues" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('issueFeedback') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">{{ t('submitIssue') }}</strong>
        </a>
        <a :href="officialDownloadsHref" target="_blank" rel="noopener" data-testid="about-official-downloads" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('androidClientLabel') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">{{ officialDownloadsLabel }}</strong>
        </a>
        <a href="https://github.com/diceframe/diceframe/graphs/contributors" target="_blank" rel="noopener" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('honorsContributors') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">GitHub</strong>
        </a>
        <a href="#/legal/terms" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('honorsLegal') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">{{ t('legalTermsTitle') }}</strong>
        </a>
        <a href="#/legal/privacy" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 hover:border-[var(--accent-border)] transition-colors">
          <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('honorsLegal') }}</span>
          <strong class="block text-xs text-[var(--text-primary)] truncate">{{ t('legalPrivacyTitle') }}</strong>
        </a>
      </nav>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <a href="https://github.com/diceframe/diceframe" target="_blank" rel="noopener" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 hover:brightness-110 transition-all">
          <strong class="inline-flex items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]"><Star class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('starOnGithub') }}</strong>
          <small class="block text-xs text-[var(--text-muted)] mt-1">{{ t('starOnGithubHint') }}</small>
        </a>
        <a href="https://afdian.com/a/EOEOY" target="_blank" rel="noopener" class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_34%,transparent)] bg-[var(--danger-soft)] p-3.5 hover:brightness-110 transition-all">
          <strong class="inline-flex items-center gap-1.5 text-[13px] font-semibold text-[var(--text-primary)]"><Heart class="h-4 w-4 text-[var(--danger)]" />{{ t('supportProject') }}</strong>
          <small class="block text-xs text-[var(--text-muted)] mt-1">{{ t('supportProjectText') }}</small>
        </a>
      </div>
    </section>

    <!-- Updates, Channel, Rollback, Test Timeout & Runtime Logs -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <AppUpdateCard />

      <div class="px-4 py-3.5 flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <strong class="text-[13px] font-semibold">{{ t('timeoutSecondsLabel') }}</strong>
          <input
            type="number"
            min="5"
            max="300"
            :value="Number(store.config.test_timeout_seconds ?? 15)"
            class="h-8 w-24 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-xs text-[var(--text-primary)]"
            @input="store.config.test_timeout_seconds = Number(($event.target as HTMLInputElement).value) || 15"
          />
        </div>
        <DfButton size="xs" variant="primary" :loading="busy" @click="saveMaintenanceSettings">{{ t('saveAction') }}</DfButton>
      </div>

      <div class="px-4 py-3.5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <strong class="block text-[13px] font-semibold">{{ t('runtimeLogsTitle') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">
            {{ runtimeLogs ? `${t('runtimeLogsUsage', { count: runtimeLogs.file_count, size: formatRuntimeBytes(runtimeLogs.total_bytes) })} · ${runtimeLogs.retention_days}d` : t('runtimeLogsUnavailable') }}
          </small>
        </div>
        <div class="flex gap-2">
          <DfButton size="xs" :disabled="!runtimeLogs?.file_count" @click="exportLogs"><Download class="h-3.5 w-3.5" /><span>{{ t('runtimeLogsExportAction') }}</span></DfButton>
          <DfButton size="xs" variant="danger" @click="clearLogs"><Trash2 class="h-3.5 w-3.5" /><span>{{ t('runtimeLogsClearAction') }}</span></DfButton>
        </div>
      </div>
      <StoreCoverCache />
    </section>

    <UiBundleCard />
  </div>
</template>
