<script setup lang="ts">
import { Bot } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import BotBindPanel from '@/components/common/BotBindPanel.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  open: boolean
  gameKey: string
}>()

const emit = defineEmits<{ close: [] }>()
const { t } = useAppLocale()
</script>

<template>
  <DfModal :open="open && Boolean(gameKey)" :title="t('botBind')" width="max-w-xl" @close="emit('close')">
    <div v-if="open && gameKey" class="space-y-3">
      <p class="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
        <Bot class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ t('botBindModalLead') }}</span>
      </p>
      <BotBindPanel :game-key="gameKey" />
    </div>
    <template #footer>
      <DfButton size="sm" variant="primary" @click="emit('close')">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
