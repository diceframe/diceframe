<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ExternalLink, History, Sparkles } from 'lucide-vue-next'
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
  <DfModal :open="open" :title="t('v3UpgradeTitle')" width="max-w-lg" @close="dismiss">
    <div class="space-y-4 text-xs sm:text-[13px] leading-relaxed text-[var(--text-secondary)]">
      <div class="flex items-start gap-3 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5">
        <Sparkles class="h-4 w-4 text-[var(--accent-strong)] shrink-0 mt-0.5" />
        <p class="text-[var(--text-primary)]">{{ t('v3UpgradeLead') }}</p>
      </div>
      <ul class="list-disc pl-5 space-y-1.5">
        <li>{{ t('v3UpgradePoint1') }}</li>
        <li>{{ t('v3UpgradePoint2') }}</li>
        <li>{{ t('v3UpgradePoint3') }}</li>
      </ul>
      <div class="pt-1 flex items-center justify-between gap-2 text-[11.5px] text-[var(--text-muted)]">
        <span>{{ t('v3UpgradeFallbackHint') }}</span>
        <button
          type="button"
          class="inline-flex items-center gap-1 text-[var(--text-secondary)] hover:text-[var(--accent-strong)] underline-offset-2 hover:underline shrink-0 cursor-pointer"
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
        class="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] transition-colors"
      >
        <ExternalLink class="h-3.5 w-3.5" />
        <span>{{ t('v3UpgradeFeedbackAction') }}</span>
      </a>
      <DfButton variant="primary" size="sm" @click="dismiss">
        {{ t('v3UpgradeStartAction') }}
      </DfButton>
    </template>
  </DfModal>
</template>
