<script setup lang="ts">
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'

withDefaults(defineProps<{
  open: boolean
  busy?: boolean
}>(), {
  busy: false,
})

const emit = defineEmits<{
  cancel: []
  confirm: []
}>()

const { t } = useAppLocale()
</script>

<template>
  <DfModal
    :open="open"
    :title="t('pluginSandboxConfirmTitle')"
    width="max-w-lg"
    tier="top"
    @close="emit('cancel')"
  >
    <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
      {{ t('pluginSandboxConfirmBody') }}
    </p>
    <template #footer>
      <div class="flex items-center justify-end gap-2 w-full">
        <DfButton variant="ghost" :disabled="busy" data-testid="plugin-sandbox-cancel" @click="emit('cancel')">
          {{ t('cancel') }}
        </DfButton>
        <DfButton variant="primary" :loading="busy" data-testid="plugin-sandbox-confirm" @click="emit('confirm')">
          {{ t('pluginSandboxConfirmAction') }}
        </DfButton>
      </div>
    </template>
  </DfModal>
</template>
