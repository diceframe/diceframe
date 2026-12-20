<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { KeyRound } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage, storeRoomToken } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  mode?: 'verify' | 'manage'
  hasPassword?: boolean
}>(), {
  mode: 'verify',
  hasPassword: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  verified: []
  changed: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const password = ref('')
const busy = ref(false)
const error = ref('')

const statusText = computed(() => (props.hasPassword ? t('roomPasswordConfigured') : t('roomPasswordUnconfigured')))

watch(() => props.open, (isOpen) => {
  if (isOpen) {
    password.value = ''
    error.value = ''
  }
})

function close() {
  if (!busy.value) emit('update:open', false)
}

async function submitVerify() {
  if (!props.gameKey || !password.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const res = await gamesApi.verifyRoomPassword(props.gameKey, password.value)
    if (res.ok === false || !res.room_token) {
      throw new Error(res.error || t('requestFailed'))
    }
    storeRoomToken(props.gameKey, res.room_token)
    emit('verified')
    emit('update:open', false)
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}

async function submitManage(nextValue: string) {
  if (!props.gameKey || busy.value) return
  if (nextValue && nextValue.length < 4) {
    error.value = t('roomPasswordTooShort', { min: 4 })
    return
  }
  busy.value = true
  error.value = ''
  try {
    const res = await gamesApi.setRoomPassword(props.gameKey, nextValue)
    if (res.ok === false) throw new Error(t('requestFailed'))
    toast.success(nextValue ? t('roomPasswordUpdated') : t('roomPasswordCleared'))
    emit('changed')
    emit('update:open', false)
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <DfModal :open="open" :title="t('roomPassword')" width="max-w-md" @close="close">
    <div class="space-y-3 text-xs">
      <div class="flex items-center gap-2 text-[var(--accent-strong)] font-semibold">
        <KeyRound class="h-4 w-4 shrink-0" />
        <span>{{ mode === 'manage' ? statusText : t('roomPasswordPrompt') }}</span>
      </div>
      <p class="text-[var(--text-muted)] leading-relaxed">
        {{ mode === 'manage' ? t('roomPasswordDialogHint') : t('roomPasswordHelp') }}
      </p>
      <div class="space-y-1.5">
        <label class="font-semibold text-[var(--text-secondary)]">
          {{ mode === 'manage' ? t('roomPasswordNewLabel') : t('roomPasswordLabel') }}
        </label>
        <DfInput
          v-model="password"
          type="password"
          :placeholder="mode === 'manage' ? t('roomPasswordNewPlaceholder') : t('roomPasswordPlaceholder')"
          :disabled="busy"
          @keydown.enter.prevent="mode === 'manage' ? submitManage(password) : submitVerify()"
        />
      </div>
      <p v-if="error" class="text-[var(--danger)]" role="alert">{{ error }}</p>
    </div>

    <template #footer>
      <DfButton variant="ghost" :disabled="busy" @click="close">{{ t('roomPasswordCancel') }}</DfButton>
      <template v-if="mode === 'manage'">
        <DfButton v-if="hasPassword" variant="danger" :loading="busy" @click="submitManage('')">
          {{ t('roomPasswordRemove') }}
        </DfButton>
        <DfButton variant="primary" :loading="busy" :disabled="!password" @click="submitManage(password)">
          {{ t('roomPasswordSave') }}
        </DfButton>
      </template>
      <DfButton v-else variant="primary" :loading="busy" :disabled="!password" @click="submitVerify">
        {{ t('confirm') }}
      </DfButton>
    </template>
  </DfModal>
</template>
