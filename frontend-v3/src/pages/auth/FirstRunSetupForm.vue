<script setup lang="ts">
import { ref } from 'vue'
import { Copy, Eye, EyeOff, Sparkles } from 'lucide-vue-next'
import { configApi } from '@/api/endpoints'
import { errorMessage, setAccessToken } from '@/api/client'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

defineProps<{
  mode: string
  disabled?: boolean
}>()

const emit = defineEmits<{
  completed: []
  'switch-login': []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const password = ref('')
const confirmPassword = ref('')
const showPassword = ref(false)
const busy = ref(false)
const error = ref('')

function generateRandom() {
  const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
  const bytes = new Uint8Array(14)
  globalThis.crypto?.getRandomValues?.(bytes)
  let out = ''
  for (let i = 0; i < bytes.length; i += 1) {
    out += alphabet[bytes[i]! % alphabet.length]
  }
  password.value = out
  confirmPassword.value = out
  showPassword.value = true
}

async function copyPassword() {
  if (!password.value.trim()) return
  if (await copyToClipboard(password.value.trim())) toast.success(t('copied'))
}

async function onSubmit() {
  const val = password.value.trim()
  if (val.length < 6) {
    error.value = t('passwordTooShort')
    return
  }
  if (val !== confirmPassword.value.trim()) {
    error.value = t('passwordMismatch')
    return
  }
  busy.value = true
  error.value = ''
  try {
    await configApi.completeFirstRunSetup(val)
    setAccessToken(val)
    emit('completed')
  } catch (err) {
    error.value = errorMessage(err) || t('validationFailed')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="space-y-3.5" @submit.prevent="onSubmit">
    <label class="block space-y-2 text-xs font-medium text-[var(--text-secondary)]">
      <div class="flex items-center justify-between gap-2">
        <span>{{ t('firstRunNewPasswordLabel') }}</span>
        <div class="flex items-center gap-2">
          <button
            type="button"
            class="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--accent-strong)] hover:underline cursor-pointer"
            @click="generateRandom"
          >
            <Sparkles class="h-3 w-3" />
            <span>{{ t('firstRunGenerateRandom') }}</span>
          </button>
          <button
            v-if="password.trim()"
            type="button"
            class="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
            @click="copyPassword"
          >
            <Copy class="h-3 w-3" />
            <span>{{ t('copy') }}</span>
          </button>
        </div>
      </div>
      <div class="relative">
        <input
          v-model="password"
          :type="showPassword ? 'text' : 'password'"
          autocomplete="new-password"
          :placeholder="t('firstRunNewPasswordPlaceholder')"
          class="h-11 w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 pl-3.5 pr-10 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)] focus:bg-[var(--bg-surface-1)] transition-colors"
        />
        <button
          type="button"
          class="absolute right-2.5 top-1/2 -translate-y-1/2 h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
          :aria-label="showPassword ? t('hidePassword') : t('showPassword')"
          @click="showPassword = !showPassword"
        >
          <EyeOff v-if="showPassword" class="h-4 w-4" />
          <Eye v-else class="h-4 w-4" />
        </button>
      </div>
    </label>

    <label class="block space-y-2 text-xs font-medium text-[var(--text-secondary)]">
      <span>{{ t('firstRunConfirmPassword') }}</span>
      <input
        v-model="confirmPassword"
        :type="showPassword ? 'text' : 'password'"
        autocomplete="new-password"
        :placeholder="t('firstRunConfirmPassword')"
        class="h-11 w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 px-3.5 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)] focus:bg-[var(--bg-surface-1)] transition-colors"
      />
    </label>

    <button
      type="submit"
      :disabled="busy || disabled"
      class="h-11 w-full rounded-[10px] text-sm font-semibold tracking-wide cursor-pointer transition-all disabled:opacity-50"
      :class="mode === 'dark'
        ? 'bg-[var(--auth-cta-on-dark-bg)] text-[var(--auth-cta-on-dark-fg)] hover:bg-white'
        : 'bg-[var(--auth-cta-on-light-bg)] text-[var(--auth-cta-on-light-fg)] hover:bg-[var(--auth-cta-on-light-hover)]'"
    >
      {{ busy ? t('validating') : t('firstRunSubmitAction') }}
    </button>

    <p v-if="error" class="rounded-lg bg-[var(--danger-soft)] border border-[color-mix(in_srgb,var(--danger)_30%,transparent)] px-3 py-2 text-xs text-[var(--danger)]">
      {{ error }}
    </p>

    <div class="text-center">
      <button
        type="button"
        class="text-xs text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer"
        @click="emit('switch-login')"
      >
        {{ t('firstRunSwitchToLogin') }}
      </button>
    </div>
  </form>
</template>
