<script setup lang="ts">
import { ref } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  gameKey: string
  disabled?: boolean
}>()

const emit = defineEmits<{
  ran: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const command = ref('')
const busy = ref(false)

async function run() {
  const text = command.value.trim()
  if (!props.gameKey || !text || busy.value || props.disabled) return
  busy.value = true
  try {
    await gamesApi.gmCommand(props.gameKey, text)
    command.value = ''
    toast.success(t('settingsSaved'))
    emit('ran')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

function onEnter(e: KeyboardEvent) {
  if (e.isComposing || e.keyCode === 229) return
  e.preventDefault()
  void run()
}
</script>

<template>
  <div class="space-y-1.5">
    <div class="flex gap-2">
      <DfInput
        v-model="command"
        :placeholder="t('gmCommandPlaceholder')"
        :aria-label="t('gmGroupHostCommand')"
        :disabled="disabled || busy"
        class="placeholder:text-[var(--text-secondary)]"
        @keydown.enter="onEnter"
      />
      <DfButton size="md" variant="outline" :loading="busy" :disabled="disabled || busy || !command.trim()" @click="run">
        {{ t('gmCommandRun') }}
      </DfButton>
    </div>
    <p class="text-[11px] leading-relaxed text-[var(--text-secondary)]">{{ t('gmCommandHint') }}</p>
  </div>
</template>
