<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { LogEntry } from '@/api/types'
import { renderMarkdown } from '@/lib/markdown'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { extractStoryRecapText } from '@/features/play/storyRecap'

const props = defineProps<{
  gameKey: string
  open: boolean
  log?: LogEntry[]
}>()

const emit = defineEmits<{
  close: []
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

// 4. Story Recap
const recapText = ref('')
const recapBusy = ref(false)

const latestExistingRecap = computed(() => {
  const entries = props.log || []
  for (let i = entries.length - 1; i >= 0; i -= 1) {
    const recaps = entries[i]?.story_recaps
    if (!Array.isArray(recaps)) continue
    for (let j = recaps.length - 1; j >= 0; j -= 1) {
      const text = typeof recaps[j]?.text === 'string' ? recaps[j]!.text.trim() : ''
      if (text) return text
    }
  }
  return ''
})

async function generateRecap() {
  if (!props.gameKey || recapBusy.value) return
  recapBusy.value = true
  try {
    const res = await gamesApi.storyRecap(props.gameKey)
    if (res?.ok === false) {
      throw new Error(String((res as Record<string, unknown>).error || t('requestFailed')))
    }
    const text = extractStoryRecapText(res)
    if (text) {
      recapText.value = text
      emit('refresh')
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    recapBusy.value = false
  }
}

watch(() => props.gameKey, () => { recapText.value = '' })
watch(() => props.open, (isOpen) => {
  if (!isOpen) return
  if (latestExistingRecap.value) {
    recapText.value = latestExistingRecap.value
  }
})
</script>

<template>
  <!-- Story Recap Modal -->
  <DfModal :open="open" :title="t('storyRecap')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-3 min-h-[120px]">
      <p v-if="recapBusy" class="text-xs text-[var(--text-muted)]">{{ t('storyRecapGenerating') }}</p>
      <div v-else-if="recapText" class="df-prose text-[14px]" v-html="renderMarkdown(recapText)" />
      <p v-else class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
    </div>
    <template #footer>
      <DfButton variant="outline" :loading="recapBusy" @click="generateRecap">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ recapText ? t('regenerate') : t('storyRecapGenerate') }}</span>
      </DfButton>
      <DfButton variant="primary" @click="emit('close')">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
