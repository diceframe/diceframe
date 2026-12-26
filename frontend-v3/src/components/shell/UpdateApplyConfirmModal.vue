<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { AlertTriangle, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { useUpdateStore } from '@/stores/useUpdateStore'

const { t } = useAppLocale()
const toast = useToastStore()
const updateStore = useUpdateStore()

const applying = ref(false)
const applyError = ref('')
const dismissedVersion = ref('')

const stagedVersion = computed(() => {
  const status = updateStore.appStatus
  if (!status || status.state !== 'staged') return ''
  const version = String(status.version || '').trim().replace(/^v/i, '')
  const current = String(updateStore.appCheck?.current_version || status.current_version || '').trim().replace(/^v/i, '')
  if (!version || (current && version === current)) return ''
  return version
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
  <DfModal :open="open" :title="t('updateReadyApplyTitle')" width="440px" @close="dismiss">
    <div class="space-y-3 text-xs">
      <p class="text-[var(--text-secondary)] leading-relaxed">
        {{ t('updateReadyApplyBody', { version: stagedVersion }) }}
      </p>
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
