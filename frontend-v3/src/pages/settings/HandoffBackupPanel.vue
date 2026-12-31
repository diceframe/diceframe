<script setup lang="ts">
import { computed, ref } from 'vue'
import { QrCode, ScanLine, Download, KeyRound, RotateCcw, Shield, Upload } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import HandoffQrDialog from './HandoffQrDialog.vue'
import { handoffApi, systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { FullBackupSummary } from '@/api/modules/handoff'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { formatRuntimeBytes } from './settingsFormat'

defineProps<{ qrAvailable: boolean }>()

const emit = defineEmits<{
  reloadCatalog: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const qr = ref<InstanceType<typeof HandoffQrDialog> | null>(null)

// ---- Export state ----
const includeSecrets = ref(false)
const exportPassphrase = ref('')
const exporting = ref(false)

// ---- Restore state ----
const backupFile = ref<File | null>(null)
const restorePassphrase = ref('')
const restoreSecrets = ref(false)
const inspecting = ref(false)
const restoring = ref(false)
const restarting = ref(false)
const needsPassphrase = ref(false)
const preview = ref<FullBackupSummary | null>(null)
const restoredDone = ref<{ files: number; backupName: string } | null>(null)

const exportBlockedByPassphrase = computed(
  () => includeSecrets.value && exportPassphrase.value.trim().length < 4,
)

async function exportBackup() {
  if (exportBlockedByPassphrase.value) {
    toast.error(t('handoffBackupPassphraseRequired'))
    return
  }
  exporting.value = true
  try {
    const pass = exportPassphrase.value.trim()
    const res = await handoffApi.exportFullBackup({
      include_secrets: includeSecrets.value,
      passphrase: pass || undefined,
    })
    const fallback = pass ? 'DiceFrame-backup.dfbackup.enc' : 'DiceFrame-backup.dfbackup.zip'
    const savedName = await downloadResponse(res, fallback)
    toast.success(t('handoffBackupExportSuccess', { name: savedName }))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    exporting.value = false
  }
}

function onFilePicked(file: File | null, fromQr = false) {
  restorePassphrase.value = ''
  backupFile.value = file
  preview.value = null
  needsPassphrase.value = false
  restoreSecrets.value = false
  restoredDone.value = null
  if (file) {
    void inspectSelectedFile(fromQr)
  }
}

async function inspectSelectedFile(notifySuccess = false) {
  const file = backupFile.value
  if (!file) return
  inspecting.value = true
  try {
    const res = await handoffApi.inspectFullBackup(file, restorePassphrase.value.trim())
    if (res.needs_passphrase) {
      needsPassphrase.value = true
      preview.value = null
      if (notifySuccess) toast.info(t('handoffBackupDecryptLabel'))
      return
    }
    needsPassphrase.value = false
    preview.value = res.backup || null
    if (notifySuccess && preview.value) toast.success(t('handoffBackupPreviewTitle'))
  } catch (err) {
    preview.value = null
    toast.error(errorMessage(err))
  } finally {
    inspecting.value = false
  }
}

async function runRestore() {
  const file = backupFile.value
  if (!file || !preview.value) return
  const ok = await toast.confirm({
    title: t('handoffBackupRestoreConfirmTitle'),
    content: restoreSecrets.value
      ? t('handoffBackupRestoreConfirmWithSecrets')
      : t('handoffBackupRestoreConfirmBody'),
    danger: true,
  })
  if (!ok) return

  restoring.value = true
  try {
    const res = await handoffApi.restoreFullBackup(file, {
      passphrase: restorePassphrase.value.trim() || undefined,
      restore_secrets: restoreSecrets.value,
    })
    restoredDone.value = {
      files: res.restored_files,
      backupName: res.pre_restore_backup || '',
    }
    backupFile.value = null
    preview.value = null
    restorePassphrase.value = ''
    needsPassphrase.value = false
    toast.success(t('handoffBackupRestoreSuccess', { count: res.restored_files }))
    emit('reloadCatalog')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    restoring.value = false
  }
}

async function triggerRestart() {
  restarting.value = true
  try {
    await systemApi.restart()
    toast.success(t('handoffBackupRestarting'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    restarting.value = false
  }
}
</script>

<template>
  <div class="space-y-4">
    <HandoffQrDialog v-if="qrAvailable" ref="qr" kind="backup" @received="file => onFilePicked(file, true)" />
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-4">
      <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffBackupRestoreTitle') }}</h3>
          <p class="text-xs text-[var(--text-muted)] mt-1 leading-relaxed">{{ t('handoffBackupRestoreDesc') }}</p>
        </div>
        <DfButton v-if="preview" size="sm" variant="outline" :disabled="restoring" @click="onFilePicked(null)">
          {{ t('cancel') }}
        </DfButton>
        <DfButton v-else-if="qrAvailable" size="sm" variant="primary" class="w-full sm:w-auto" :disabled="inspecting || restoring" @click="qr?.scan()">
          <ScanLine class="size-4" />{{ t('handoffQrReceiveBackup') }}
        </DfButton>
      </div>

      <DfAlert v-if="restoredDone" variant="success" :title="t('handoffBackupRestoredTitle')">
        <div class="space-y-2.5">
          <p>{{ t('handoffBackupRestoredRestartHint', { count: restoredDone.files }) }}</p>
          <p v-if="restoredDone.backupName" class="text-xs font-mono opacity-85">
            {{ t('handoffBackupPreRestoreNote', { name: restoredDone.backupName }) }}
          </p>
          <div>
            <DfButton size="xs" variant="primary" :loading="restarting" @click="triggerRestart">
              <RotateCcw class="h-3.5 w-3.5" />
              <span>{{ t('handoffBackupRestartNow') }}</span>
            </DfButton>
          </div>
        </div>
      </DfAlert>

      <DfFilePicker
        v-if="!preview"
        :file="backupFile"
        :disabled="inspecting || restoring"
        :button-label="t('handoffBackupPickAction')"
        :placeholder="t('handoffBackupPickPlaceholder')"
        @update:file="onFilePicked"
      />

      <div
        v-if="needsPassphrase && backupFile"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 flex flex-wrap items-end gap-3"
      >
        <DfField :label="t('handoffBackupDecryptLabel')" class="flex-1 min-w-[220px]" required>
          <DfInput
            v-model="restorePassphrase"
            type="password"
            :placeholder="t('handoffBackupDecryptPlaceholder')"
          />
        </DfField>
        <DfButton
          size="sm"
          variant="primary"
          :loading="inspecting"
          :disabled="!restorePassphrase.trim()"
          @click="inspectSelectedFile()"
        >
          <KeyRound class="h-3.5 w-3.5" />
          <span>{{ t('handoffBackupDecryptAction') }}</span>
        </DfButton>
      </div>

      <div
        v-if="preview"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/25 p-4 space-y-3"
      >
        <div class="flex flex-wrap items-center gap-2">
          <strong class="text-[13.5px] font-semibold text-[var(--text-primary)]">
            {{ t('handoffBackupPreviewTitle') }}
          </strong>
          <DfBadge size="sm" variant="accent">v{{ preview.app_version || '?' }}</DfBadge>
          <DfBadge v-if="preview.encrypted" size="sm" variant="success">AES-256-GCM</DfBadge>
          <DfBadge v-if="preview.include_secrets" size="sm" variant="warning">
            {{ t('handoffBackupContainsSecrets') }}
          </DfBadge>
        </div>

        <p class="text-xs text-[var(--text-secondary)]">
          {{ t('handoffBackupPreviewStats', {
            files: preview.file_count,
            size: formatRuntimeBytes(preview.total_bytes),
            saves: preview.categories.saves ?? 0,
            dbs: preview.categories.databases ?? 0,
            plugins: preview.categories.plugins ?? 0,
          }) }}
        </p>

        <div
          v-if="preview.include_secrets"
          class="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-[var(--border-subtle)]"
        >
          <span class="text-xs text-[var(--text-secondary)]">{{ t('handoffBackupRestoreSecretsHint') }}</span>
          <DfSwitch v-model="restoreSecrets" :label="t('handoffBackupRestoreSecretsToggle')" />
        </div>

        <div class="flex justify-end pt-1">
          <DfButton size="sm" variant="danger" class="w-full sm:w-auto" :loading="restoring" @click="runRestore">
            <Upload class="h-3.5 w-3.5" />
            <span>{{ t('handoffBackupRestoreAction') }}</span>
          </DfButton>
        </div>
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-4">
      <div>
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffBackupExportTitle') }}</h3>
        <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('handoffBackupExportDesc') }}</p>
      </div>

      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <Shield class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('handoffBackupIncludeSecretsLabel') }}</span>
          </div>
          <DfSwitch v-model="includeSecrets" :label="t('handoffBackupIncludeSecretsToggle')" />
        </div>
        <p class="text-xs text-[var(--text-muted)]">{{ t('handoffBackupIncludeSecretsHint') }}</p>

        <DfField
          :label="includeSecrets ? t('handoffBackupPassphraseRequiredLabel') : t('handoffBackupPassphraseOptionalLabel')"
          :required="includeSecrets"
          :hint="t('handoffBackupPassphraseHint')"
        >
          <DfInput
            v-model="exportPassphrase"
            type="password"
            :placeholder="t('handoffBackupPassphrasePlaceholder')"
          />
        </DfField>
      </div>

      <div class="flex flex-wrap justify-end gap-2">
        <DfButton
          v-if="qrAvailable"
          size="sm" variant="primary"
          :disabled="exportBlockedByPassphrase || exporting || restoring"
          @click="qr?.send({
            kind: 'backup', include_secrets: includeSecrets, passphrase: exportPassphrase.trim() || undefined,
          }, includeSecrets ? t('handoffBackupContainsSecrets') : t('handoffTabBackup'))"
        >
          <QrCode class="size-4" />{{ t('handoffQrSendBackup') }}
        </DfButton>
        <DfButton
          size="sm"
          variant="default"
          :loading="exporting"
          :disabled="exportBlockedByPassphrase"
          @click="exportBackup"
        >
          <Download class="h-3.5 w-3.5" />
          <span>{{ t('handoffBackupExportAction') }}</span>
        </DfButton>
      </div>
    </section>
  </div>
</template>
