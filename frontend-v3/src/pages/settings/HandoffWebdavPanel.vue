<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Cloud, Shield } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import HandoffCompareList from './HandoffCompareList.vue'
import { handoffApi } from '@/api/endpoints'
import { ApiError, errorMessage } from '@/api/client'
import type { HandoffCompareRow, HandoffStrategy, HandoffWebdavConfig } from '@/api/modules/handoff'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const emit = defineEmits<{
  reloadCatalog: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const loaded = ref(false)
const saving = ref(false)
const comparing = ref(false)
const actionBusy = ref('')
const compareRows = ref<HandoffCompareRow[]>([])
const savedConfig = ref<HandoffWebdavConfig | null>(null)
const form = reactive({
  enabled: false,
  url: '',
  username: '',
  password: '',
  remote_dir: 'diceframe-handoff',
  encrypted: true,
  passphrase: '',
})

const isDirty = computed(() => {
  if (!loaded.value || !savedConfig.value) return false
  const s = savedConfig.value
  return (
    form.enabled !== s.enabled
    || form.url.trim() !== s.url
    || form.username.trim() !== s.username
    || form.remote_dir.trim() !== s.remote_dir
    || form.encrypted !== s.encrypted
    || Boolean(form.password)
    || Boolean(form.passphrase)
  )
})

function isConflictError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 409 || err.code === 'HANDOFF_CONFLICT')
}

function applySnapshot(cfg: HandoffWebdavConfig) {
  savedConfig.value = { ...cfg }
  form.enabled = cfg.enabled
  form.url = cfg.url
  form.username = cfg.username
  form.remote_dir = cfg.remote_dir || 'diceframe-handoff'
  form.encrypted = cfg.encrypted
  form.password = ''
  form.passphrase = ''
  loaded.value = true
}

async function loadConfig() {
  try {
    const res = await handoffApi.getWebdavConfig()
    applySnapshot(res.webdav)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function save(): Promise<boolean> {
  saving.value = true
  try {
    const payload: Parameters<typeof handoffApi.saveWebdavConfig>[0] = {
      enabled: form.enabled,
      url: form.url.trim(),
      username: form.username.trim(),
      remote_dir: form.remote_dir.trim() || 'diceframe-handoff',
      encrypted: form.encrypted,
    }
    if (form.password) payload.password = form.password
    if (form.passphrase) payload.passphrase = form.passphrase
    const res = await handoffApi.saveWebdavConfig(payload)
    applySnapshot(res.webdav)
    toast.success(t('handoffWebdavSaved'))
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    return false
  } finally {
    saving.value = false
  }
}

function resetDrafts() {
  if (savedConfig.value) applySnapshot(savedConfig.value)
}

async function scanWebdav() {
  if (isDirty.value) {
    const ok = await save()
    if (!ok) return
  }
  comparing.value = true
  try {
    const res = await handoffApi.compareWebdav()
    compareRows.value = res.items || []
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    comparing.value = false
  }
}

async function transferRow(direction: 'pull' | 'push', row: HandoffCompareRow) {
  actionBusy.value = `${direction}:${row.sync_id}`
  const run = (strategy: HandoffStrategy) =>
    direction === 'pull'
      ? handoffApi.pullWebdav(row.sync_id, strategy)
      : handoffApi.pushWebdav(row.sync_id, strategy)
  try {
    await run('fast_forward')
    toast.success(direction === 'pull' ? t('handoffPullSuccess') : t('handoffPushSuccess'))
    await scanWebdav()
    emit('reloadCatalog')
  } catch (err) {
    if (isConflictError(err)) {
      const ok = await toast.confirm({
        title: t('handoffConflictTitle'),
        content: t('handoffConflictOverwriteConfirm'),
        danger: true,
      })
      if (ok) {
        try {
          await run('overwrite')
          toast.success(direction === 'pull' ? t('handoffPullSuccess') : t('handoffPushSuccess'))
          await scanWebdav()
          emit('reloadCatalog')
          return
        } catch (retryErr) {
          toast.error(errorMessage(retryErr))
          return
        }
      }
      return
    }
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = ''
  }
}

defineExpose({ isDirty, saving, save, resetDrafts })

onMounted(() => { void loadConfig() })
</script>

<template>
  <div class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffWebdavConfigTitle') }}</h3>
          <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('handoffWebdavConfigDesc') }}</p>
        </div>
        <DfSwitch v-model="form.enabled" :label="t('handoffWebdavEnableLabel')" />
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField :label="t('handoffWebdavUrlLabel')">
          <DfInput v-model="form.url" :placeholder="t('handoffWebdavUrlPlaceholder')" />
        </DfField>
        <DfField :label="t('handoffWebdavDirLabel')">
          <DfInput v-model="form.remote_dir" placeholder="diceframe-handoff" />
        </DfField>
        <DfField :label="t('handoffWebdavUserLabel')">
          <DfInput v-model="form.username" :placeholder="t('handoffWebdavUserPlaceholder')" />
        </DfField>
        <DfField :label="t('handoffWebdavPasswordLabel')">
          <DfInput
            v-model="form.password"
            type="password"
            :placeholder="savedConfig?.password_configured ? t('handoffSecretConfiguredPlaceholder') : t('handoffWebdavPasswordPlaceholder')"
          />
        </DfField>
      </div>

      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <Shield class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('handoffWebdavEncryptTitle') }}</span>
          </div>
          <DfSwitch v-model="form.encrypted" :label="t('handoffWebdavEncryptToggle')" />
        </div>
        <DfField
          v-if="form.encrypted"
          :label="t('handoffWebdavPassphraseLabel')"
          :hint="t('handoffWebdavPassphraseHint')"
        >
          <DfInput
            v-model="form.passphrase"
            type="password"
            :placeholder="savedConfig?.passphrase_configured ? t('handoffSecretConfiguredPlaceholder') : t('handoffWebdavPassphrasePlaceholder')"
          />
        </DfField>
      </div>

      <div class="flex flex-wrap items-center justify-end gap-2">
        <DfButton size="sm" :loading="saving" @click="save">
          <span>{{ t('saveAction') }}</span>
        </DfButton>
        <DfButton
          size="sm"
          variant="primary"
          :disabled="!form.enabled || !form.url.trim()"
          :loading="comparing"
          @click="scanWebdav"
        >
          <Cloud class="h-3.5 w-3.5" />
          <span>{{ t('handoffWebdavScanAction') }}</span>
        </DfButton>
      </div>
    </section>

    <section
      v-if="compareRows.length || comparing"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3"
    >
      <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffWebdavSnapshotsTitle') }}</h3>
      <HandoffCompareList
        :items="compareRows"
        :busy-id="actionBusy"
        :push-label="t('handoffWebdavPushAction')"
        :pull-label="t('handoffWebdavPullAction')"
        @pull="transferRow('pull', $event)"
        @push="transferRow('push', $event)"
      />
    </section>
  </div>
</template>
