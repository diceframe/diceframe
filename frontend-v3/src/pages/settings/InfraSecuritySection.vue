<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { QrCode, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DevicePairingPanel from '@/components/common/DevicePairingPanel.vue'
import HubPrivacyCard from './HubPrivacyCard.vue'
import SecurityTlsCard from './SecurityTlsCard.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { isSecuritySectionDirty } from './settingsDirty'

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

const newPass = ref('')
const confirmPass = ref('')
const loginHistory = ref<Array<{ at: string; ip: string; success: boolean }>>([])
const loginPage = ref(1)
const pairingPanelRef = ref<InstanceType<typeof DevicePairingPanel> | null>(null)

const pagedLoginHistory = computed(() => {
  const start = (loginPage.value - 1) * 10
  return loginHistory.value.slice(start, start + 10)
})
const loginTotalPages = computed(() => Math.max(1, Math.ceil(loginHistory.value.length / 10)))

async function loadSecurityData() {
  try {
    const hist = await configApi.loginHistory()
    loginHistory.value = hist.entries || []
    loginPage.value = 1
  } catch { /* ignore */ }
  await nextTick()
  void pairingPanelRef.value?.initialize()
}

async function savePassword(): Promise<boolean> {
  if (newPass.value.length < 6) { toast.error(t('passwordTooShort')); return false }
  if (newPass.value !== confirmPass.value) { toast.error(t('passwordMismatch')); return false }
  try {
    await configApi.updateAccessPassword(newPass.value)
    newPass.value = confirmPass.value = ''
    toast.success(t('accessPasswordUpdated'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false }
}

const isDirty = computed(() => {
  if (!store.loaded) return false
  return isSecuritySectionDirty({ newPass: newPass.value, confirmPass: confirmPass.value })
})

function resetDrafts() {
  newPass.value = ''
  confirmPass.value = ''
}

defineExpose({ isDirty, save: savePassword, resetDrafts })

onMounted(() => { void loadSecurityData() })
</script>

<template>
  <!-- SECURITY, SINGLE DEVICE PAIRING CARD & PAGINATED LOGIN HISTORY -->
  <div class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3.5">
      <div class="flex items-center justify-between">
        <h3 class="text-sm font-semibold">{{ t('accessPassword') }}</h3>
        <span v-if="store.config.access_password?.configured" class="text-xs font-mono text-[var(--success)]">
          {{ store.config.access_password.masked || t('ready') }}
        </span>
      </div>
      <p class="text-xs text-[var(--text-muted)]">{{ t('accessPasswordHelp') }}</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfInput v-model="newPass" type="password" :placeholder="t('newPassword')" />
        <DfInput v-model="confirmPass" type="password" :placeholder="t('repeatPassword')" />
      </div>
      <div class="flex justify-end">
        <DfButton size="sm" variant="primary" @click="savePassword">{{ t('savePassword') }}</DfButton>
      </div>
    </section>

    <!-- HTTPS / TLS Transport & Certificates -->
    <SecurityTlsCard />

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center justify-between gap-2">
        <h3 class="text-sm font-semibold inline-flex items-center gap-2"><QrCode class="h-4 w-4 text-[var(--accent-strong)]" />{{ t('devicePairingTitle') }}</h3>
      </header>
      <div class="p-4">
        <DevicePairingPanel ref="pairingPanelRef" :public-base-url="store.config.public_base_url || ''" />
      </div>
    </section>

    <HubPrivacyCard />

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center justify-between">
        <h3 class="text-sm font-semibold">{{ t('recentLogins') }} ({{ loginHistory.length }})</h3>
        <DfButton size="xs" @click="loadSecurityData"><RefreshCw class="h-3 w-3" /><span>{{ t('refresh') }}</span></DfButton>
      </header>
      <div class="p-4 space-y-1.5">
        <p v-if="!loginHistory.length" class="text-xs text-[var(--text-muted)]">{{ t('noLoginHistory') }}</p>
        <div v-for="(item, i) in pagedLoginHistory" :key="i" class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs px-3 py-2 rounded-lg bg-[var(--bg-surface-2)]">
          <span class="text-[var(--text-secondary)]">{{ new Date(item.at).toLocaleString() }}</span>
          <code class="font-mono text-[var(--text-muted)] break-all">{{ item.ip }}</code>
          <span :class="item.success ? 'text-[var(--success)]' : 'text-[var(--danger)]'">{{ item.success ? t('loginSucceeded') : t('loginFailed') }}</span>
        </div>
        <div v-if="loginTotalPages > 1" class="pt-2 flex items-center justify-end gap-2 text-xs">
          <DfButton size="xs" :disabled="loginPage <= 1" @click="loginPage--">←</DfButton>
          <span class="font-mono text-[var(--text-muted)]">{{ loginPage }} / {{ loginTotalPages }}</span>
          <DfButton size="xs" :disabled="loginPage >= loginTotalPages" @click="loginPage++">→</DfButton>
        </div>
      </div>
    </section>
  </div>
</template>
