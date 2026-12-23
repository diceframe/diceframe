<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Archive, ArrowRight, ExternalLink, History, MessageSquare, ShieldCheck, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'
import { useGamesStore } from '@/stores/useGamesStore'
import { useSettingsStore } from '@/stores/useSettingsStore'

const SEEN_KEY = 'df_v3_upgrade_notice_seen'
const HERO_IMAGE = '/v2-assets/ui/campaign-mountain-city.jpg'
const LEGACY_STORAGE_KEYS = [
  'trpg_access_token',
  'diceframe_announcement_read_hash',
  'trpg_auto_speak_gm',
  'trpg_tts_rate',
]

const props = defineProps<{
  enabled: boolean
}>()

const router = useRouter()
const { t } = useAppLocale()
const gamesStore = useGamesStore()
const settingsStore = useSettingsStore()
const open = ref(false)

function isAlreadySeen(): boolean {
  try {
    return localStorage.getItem(SEEN_KEY) === '1'
  } catch {
    return true
  }
}

function markSeen() {
  try {
    localStorage.setItem(SEEN_KEY, '1')
  } catch { /* ignore */ }
}

function hasExistingUserFootprint(): boolean {
  if (gamesStore.games.length > 0 || settingsStore.hasConfiguredProvider) return true
  try {
    return LEGACY_STORAGE_KEYS.some(key => Boolean(localStorage.getItem(key)))
  } catch {
    return false
  }
}

function maybeOpen() {
  if (!props.enabled || open.value || isAlreadySeen()) return
  if (!hasExistingUserFootprint()) return
  open.value = true
}

function dismiss() {
  markSeen()
  open.value = false
}

function goToFallbackSettings() {
  markSeen()
  open.value = false
  void router.push({ path: '/settings', query: { section: 'about' } })
}

watch(
  () => [props.enabled, gamesStore.games.length, settingsStore.loaded] as const,
  () => { maybeOpen() },
  { immediate: true },
)
</script>

<template>
  <DfModal :open="open" :title="t('v3UpgradeTitle')" width="max-w-3xl" @close="dismiss">
    <div>
      <div class="relative -mx-5 -mt-5 mb-4 flex min-h-[230px] items-end overflow-hidden border-b border-[var(--border-subtle)] sm:min-h-[270px]">
        <img
          :src="HERO_IMAGE"
          alt=""
          class="absolute inset-0 h-full w-full object-cover object-center"
        />
        <div class="absolute inset-0 bg-gradient-to-t from-[var(--overlay-scrim-deep)] via-[var(--overlay-scrim-deep)]/55 to-[var(--overlay-scrim-deep)]/10" />
        <div class="absolute inset-0 bg-gradient-to-r from-[var(--overlay-scrim-deep)]/75 via-[var(--overlay-scrim-deep)]/20 to-transparent" />
        <div class="relative z-10 flex w-full items-end gap-4 p-5 sm:p-6">
          <span class="grid h-11 w-11 shrink-0 place-items-center rounded-2xl border border-white/20 bg-white/10 text-[var(--accent-strong)] backdrop-blur-md">
            <Sparkles class="h-5 w-5" />
          </span>
          <p class="df-display max-w-2xl text-xl font-semibold leading-snug tracking-tight text-white sm:text-2xl">
            {{ t('v3UpgradeLead') }}
          </p>
        </div>
      </div>

      <div class="space-y-3.5">
        <div class="grid gap-3 sm:grid-cols-5">
          <article class="relative flex flex-col justify-between gap-5 overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-gradient-to-br from-[var(--success-soft)] via-[var(--bg-surface-1)]/80 to-[var(--bg-surface-2)]/55 p-4 sm:col-span-3">
            <div class="pointer-events-none absolute -right-8 -top-8 h-28 w-28 rounded-full bg-[var(--success-soft)] blur-2xl" />
            <span class="relative inline-grid h-10 w-10 place-items-center rounded-xl border border-[color-mix(in_srgb,var(--success)_35%,transparent)] bg-[var(--success-soft)] text-[var(--success)]">
              <ShieldCheck class="h-5 w-5" />
            </span>
            <p class="relative text-[13px] leading-relaxed text-[var(--text-primary)]">{{ t('v3UpgradePoint1') }}</p>
          </article>

          <div class="grid gap-3 sm:col-span-2">
            <article class="flex items-start gap-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/65 p-3.5">
              <span class="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-[var(--info-soft)] text-[var(--info)]">
                <MessageSquare class="h-4 w-4" />
              </span>
              <p class="text-xs leading-relaxed text-[var(--text-secondary)]">{{ t('v3UpgradePoint2') }}</p>
            </article>
            <article class="flex items-start gap-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/65 p-3.5">
              <span class="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-[var(--warning-soft)] text-[var(--warning)]">
                <Archive class="h-4 w-4" />
              </span>
              <p class="text-xs leading-relaxed text-[var(--text-secondary)]">{{ t('v3UpgradePoint3') }}</p>
            </article>
          </div>
        </div>

        <div class="flex flex-col gap-2.5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/55 px-3.5 py-3 text-[11.5px] sm:flex-row sm:items-center sm:justify-between">
          <span class="leading-relaxed text-[var(--text-muted)]">{{ t('v3UpgradeFallbackHint') }}</span>
          <button
            type="button"
            class="inline-flex shrink-0 items-center gap-1.5 self-start font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--accent-strong)] cursor-pointer"
            @click="goToFallbackSettings"
          >
            <History class="h-3.5 w-3.5" />
            <span>{{ t('v3UpgradeFallbackLink') }}</span>
          </button>
        </div>
      </div>
    </div>
    <template #footer>
      <a
        href="https://github.com/diceframe/diceframe/issues"
        target="_blank"
        rel="noopener"
        class="inline-flex h-10 items-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-4 text-[13px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]"
      >
        <ExternalLink class="h-3.5 w-3.5" />
        <span>{{ t('v3UpgradeFeedbackAction') }}</span>
      </a>
      <DfButton variant="primary" size="md" class="min-w-[150px]" @click="dismiss">
        <span>{{ t('v3UpgradeStartAction') }}</span>
        <ArrowRight class="h-4 w-4" />
      </DfButton>
    </template>
  </DfModal>
</template>
