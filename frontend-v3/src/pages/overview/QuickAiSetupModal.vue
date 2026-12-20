<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Play, Zap } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import QuickAiSetupForm from './QuickAiSetupForm.vue'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ open?: boolean; inline?: boolean }>()
const emit = defineEmits<{ close: []; saved: [] }>()

const router = useRouter()
const { t } = useAppLocale()
const formRef = ref<InstanceType<typeof QuickAiSetupForm> | null>(null)

watch(() => props.open, (isOpen) => {
  if (isOpen) formRef.value?.resetSaved()
})

function handleStartAdventure() {
  emit('close')
  void router.push('/create')
}
</script>

<template>
  <QuickAiSetupForm
    v-if="inline"
    ref="formRef"
    show-actions
    @saved="emit('saved')"
    @start-adventure="handleStartAdventure"
  />

  <DfModal
    v-else
    :open="Boolean(open)"
    :title="t('quickAiSetup')"
    :subtitle="t('quickAiSetupSubtitle')"
    width="max-w-xl"
    @close="emit('close')"
  >
    <QuickAiSetupForm
      ref="formRef"
      @saved="emit('saved')"
      @start-adventure="handleStartAdventure"
    />

    <template #footer>
      <template v-if="formRef?.savedReady">
        <DfButton size="sm" variant="ghost" @click="emit('close')">{{ t('close') }}</DfButton>
        <DfButton size="sm" variant="primary" @click="handleStartAdventure">
          <Play class="h-3.5 w-3.5" />
          <span>{{ t('startAdventure') }}</span>
        </DfButton>
      </template>
      <template v-else>
        <DfButton size="sm" :loading="Boolean(formRef?.testing)" @click="formRef?.testConnection()">
          <Zap class="h-3.5 w-3.5" />
          <span>{{ t('testConnection') }}</span>
        </DfButton>
        <DfButton
          size="sm"
          variant="primary"
          :loading="Boolean(formRef?.saving)"
          :disabled="!formRef?.canSave"
          @click="formRef?.saveAndActivate()"
        >
          {{ t('saveAndSetMain') }}
        </DfButton>
      </template>
    </template>
  </DfModal>
</template>
