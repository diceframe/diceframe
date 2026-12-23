<script setup lang="ts">
import { ref, watch } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { renderMarkdown } from '@/lib/markdown'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { extractStoryRecapText } from '@/features/play/storyRecap'

const props = defineProps<{
  gameKey: string
  open: boolean
}>()

const emit = defineEmits<{
  close: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

// 4. Story Recap
const recapText = ref('')
const recapBusy = ref(false)

async function generateRecap() {
  if (!props.gameKey) return
  recapBusy.value = true
  try {
    const res = await gamesApi.storyRecap(props.gameKey)
    recapText.value = extractStoryRecapText(res)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    recapBusy.value = false
  }
}

watch(() => props.gameKey, () => { recapText.value = '' })
watch(() => props.open, (v) => { if (v && !recapText.value) void generateRecap() })
</script>

<template>
  <!-- Story Recap Modal -->
  <DfModal :open="open" :title="t('storyRecap')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-3 min-h-[120px]">
      <p v-if="recapBusy" class="text-xs text-[var(--text-muted)]">{{ t('loading') }}…</p>
      <div v-else-if="recapText" class="df-prose text-[14px]" v-html="renderMarkdown(recapText)" />
      <p v-else class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
    </div>
    <template #footer>
      <DfButton variant="outline" :loading="recapBusy" @click="generateRecap">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('refresh') }}</span>
      </DfButton>
      <DfButton variant="primary" @click="emit('close')">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
