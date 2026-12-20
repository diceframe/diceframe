<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import DfModal from '@/components/ui/DfModal.vue'
import DevicePairingPanel from '@/components/common/DevicePairingPanel.vue'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: [] }>()

const { t } = useAppLocale()
const settingsStore = useSettingsStore()
const panelRef = ref<InstanceType<typeof DevicePairingPanel> | null>(null)

watch(() => props.open, async (isOpen) => {
  if (!isOpen) {
    panelRef.value?.expireCode()
    return
  }
  if (!settingsStore.loaded) {
    await settingsStore.load().catch(() => null)
  }
  await nextTick()
  await panelRef.value?.initialize()
})
</script>

<template>
  <DfModal :open="open" :title="t('pairingTitle')" width="max-w-md" @close="emit('close')">
    <DevicePairingPanel
      ref="panelRef"
      :public-base-url="settingsStore.config.public_base_url"
      auto-issue
    />
  </DfModal>
</template>
