<script setup lang="ts">
import { Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'

const open = defineModel<boolean>('open', { required: true })
const prompt = defineModel<string>('prompt', { required: true })

defineProps<{
  busy: boolean
}>()

const emit = defineEmits<{
  generate: []
}>()

const { t } = useAppLocale()
</script>

<template>
  <!-- AI Character Craft Modal -->
  <DfModal :open="open" :title="t('aiGenerateCharacter')" width="max-w-md" @close="open = false">
    <div class="space-y-3">
      <textarea v-model="prompt" rows="4" :placeholder="t('characterNamePlaceholder')" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none" />
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="open = false">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="busy" :disabled="!prompt.trim()" @click="emit('generate')">
        <Sparkles class="h-3.5 w-3.5" /><span>{{ t('aiGenerateCharacter') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
