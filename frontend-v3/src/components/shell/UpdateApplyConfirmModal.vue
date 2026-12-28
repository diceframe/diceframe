<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { AlertTriangle, RefreshCw, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { selectReleaseNotes } from '@/lib/releaseNotes'
import { useToastStore } from '@/stores/useToastStore'
import { useUpdateStore } from '@/stores/useUpdateStore'

const { locale, t } = useAppLocale()
const toast = useToastStore()
const updateStore = useUpdateStore()

const applying = ref(false)
const applyError = ref('')
const dismissedVersion = ref('')

function cleanVersion(raw?: string): string {
  return String(raw || '').trim().replace(/^v/i, '')
}

const stagedVersion = computed(() => {
  const status = updateStore.appStatus
  if (!status || status.state !== 'staged') return ''
  const version = cleanVersion(status.version)
  const current = cleanVersion(updateStore.appCheck?.current_version || status.current_version)
  if (!version || (current && version === current)) return ''
  return version
})
const stagedReleaseNotesRaw = computed(() => {
  const persisted = String(updateStore.appStatus?.release_notes || '').trim()
  if (persisted) return persisted
  const latest = cleanVersion(updateStore.appLatestVersion)
  if (stagedVersion.value && latest && latest === stagedVersion.value) {
    return String(updateStore.appReleaseNotes || '').trim()
  }
  return ''
})
const releaseNotesHtml = computed(() => {
  const selected = selectReleaseNotes(stagedReleaseNotesRaw.value, locale.value).text
  return selected ? renderMarkdown(selected, { images: false }) : ''
})
const open = computed(() => Boolean(stagedVersion.value) && dismissedVersion.value !== stagedVersion.value)

watch(() => updateStore.appStatus?.state, (state) => {
  if (state !== 'staged') dismissedVersion.value = ''
})
watch(stagedVersion, () => {
  applyError.value = ''
})

function dismiss() {
  if (applying.value) return
  dismissedVersion.value = stagedVersion.value
  applyError.value = ''
}

async function confirmApply() {
  if (applying.value) return
  applying.value = true
  applyError.value = ''
  try {
    const res = await updateStore.applyAppUpdate()
    if (res && res.ok === false) {
      applyError.value = String(res.error || t('updateApplyFailed'))
      return
    }
    toast.info(t('updateApplying'))
  } catch (err) {
    applyError.value = errorMessage(err)
  } finally {
    applying.value = false
  }
}

onMounted(() => {
  void updateStore.refreshAppStatus()
})
</script>

<template>
  <DfModal :open="open" :title="t('updateReadyApplyTitle')" :width="releaseNotesHtml ? '560px' : '440px'" @close="dismiss">
    <div class="space-y-3 text-xs">
      <p class="text-[var(--text-secondary)] leading-relaxed">
        {{ t('updateReadyApplyBody', { version: stagedVersion }) }}
      </p>
      <section v-if="releaseNotesHtml" data-testid="update-apply-release-notes" class="space-y-2">
        <div class="flex items-center justify-between gap-2">
          <span class="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-[var(--text-primary)]">
            <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
            <span>{{ t('updateReadyApplyNotesTitle') }}</span>
          </span>
          <span class="shrink-0 whitespace-nowrap rounded-full border border-[var(--accent-border)]/50 bg-[var(--accent-soft)] px-2 py-0.5 font-mono text-[10.5px] font-semibold text-[var(--accent-strong)]">
            v{{ stagedVersion }}
          </span>
        </div>
        <div
          class="df-prose text-[12.5px] leading-relaxed rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 px-3.5 py-3 max-h-[min(42vh,320px)] overflow-y-auto"
          v-html="releaseNotesHtml"
        />
      </section>
      <div
        v-if="updateStore.uiHasLocalConflict"
        class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-soft)]/60 px-3 py-2 flex items-start gap-2 text-[11px] text-[var(--warning)]"
      >
        <AlertTriangle class="h-3.5 w-3.5 shrink-0 mt-0.5" />
        <span>{{ t('updateApplyUiConflictNote') }}</span>
      </div>
      <p v-if="applyError" data-testid="update-apply-error" class="text-[var(--danger)]">{{ applyError }}</p>
    </div>
    <template #footer>
      <DfButton size="sm" variant="ghost" :disabled="applying" @click="dismiss">{{ t('laterAction') }}</DfButton>
      <DfButton size="sm" variant="primary" :loading="applying" data-testid="update-apply-confirm" @click="confirmApply">
        <RefreshCw class="h-3.5 w-3.5" />
        <span>{{ t('applyUpdate') }}</span>
      </DfButton>
    </template>
  </DfModal>
  <div
    v-if="updateStore.reloadCountdown !== null"
    role="status"
    aria-live="polite"
    class="fixed left-1/2 -translate-x-1/2 bottom-20 z-[var(--z-banner)] max-w-[calc(100vw-2rem)] rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/95 backdrop-blur-md px-4 py-2.5 shadow-xl text-xs font-medium text-[var(--text-primary)] inline-flex items-center gap-2.5"
  >
    <RefreshCw class="h-4 w-4 animate-spin text-[var(--accent-strong)] shrink-0" />
    <span>{{ t('updateReloadCountdown', { seconds: updateStore.reloadCountdown }) }}</span>
  </div>
</template>
