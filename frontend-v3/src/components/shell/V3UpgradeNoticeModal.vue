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
  <DfModal :open="open" :title="t('v3UpgradeTitle')" width="max-w-2xl" @close="dismiss">
    <div class="space-y-4">
      <div class="relative overflow-hidden rounded-2xl border border-[var(--accent-border)] bg-gradient-to-br from-[var(--accent-soft)] via-[var(--bg-surface-2)] to-[var(--bg-surface-1)] p-5">
        <div class="pointer-events-none absolute -right-10 -top-12 h-40 w-40 rounded-full bg-[var(--ambient-orb-1)] blur-3xl" />
        <div class="relative flex items-start gap-4">
          <span class="grid h-11 w-11 shrink-0 place-items-center rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]">
            <Sparkles class="h-5 w-5" />
          </span>
          <p class="df-display text-[17px] font-semibold leading-snug text-[var(--text-primary)] sm:text-lg">
            {{ t('v3UpgradeLead') }}
          </p>
        </div>
      </div>

      <div class="grid gap-2.5 sm:grid-cols-3">
        <article class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-3.5 space-y-2.5">
          <span class="inline-grid h-8 w-8 place-items-center rounded-lg bg-[var(--success-soft)] text-[var(--success)]">
            <ShieldCheck class="h-4 w-4" />
          </span>
          <p class="text-xs leading-relaxed text-[var(--text-secondary)]">{{ t('v3UpgradePoint1') }}</p>
        </article>
        <article class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-3.5 space-y-2.5">
          <span class="inline-grid h-8 w-8 place-items-center rounded-lg bg-[var(--info-soft)] text-[var(--info)]">
            <MessageSquare class="h-4 w-4" />
          </span>
          <p class="text-xs leading-relaxed text-[var(--text-secondary)]">{{ t('v3UpgradePoint2') }}</p>
        </article>
        <article class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-3.5 space-y-2.5">
          <span class="inline-grid h-8 w-8 place-items-center rounded-lg bg-[var(--warning-soft)] text-[var(--warning)]">
            <Archive class="h-4 w-4" />
          </span>
          <p class="text-xs leading-relaxed text-[var(--text-secondary)]">{{ t('v3UpgradePoint3') }}</p>
        </article>
      </div>

      <div class="flex flex-col gap-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/55 px-3.5 py-3 text-[11.5px] sm:flex-row sm:items-center sm:justify-between">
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
