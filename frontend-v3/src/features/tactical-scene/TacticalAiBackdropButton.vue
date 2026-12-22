<script setup lang="ts">
import { ref } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import { errorMessage } from '@/api/client'
import { generationApi } from '@/api/endpoints'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { generatedBackgroundAssetRef } from './tacticalBackground'

const props = defineProps<{
  sceneTitle?: string
  ruleId?: string
  disabled?: boolean
}>()

const emit = defineEmits<{
  applied: [patch: Record<string, unknown>]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const generating = ref(false)

async function generateBattlemapBackdrop() {
  if (generating.value || props.disabled) return
  generating.value = true
  try {
    const status = await generationApi.imageGenerationStatus().catch(() => null)
    if (!status?.available) {
      toast.warning(t('tacticalAiBackdropNeedConfig'))
      return
    }
    const label = (props.sceneTitle || '').trim() || 'fantasy stone tavern courtyard'
    const prompt = [
      'Strictly 90-degree top-down orthographic VTT tabletop RPG battlemap,',
      `scene: ${label},`,
      'painterly high-detail lighting, atmospheric tactical terrain, NO grid lines, NO text, NO characters or tokens.',
    ].join(' ')
    const res = await generationApi.generateImage(prompt, { purpose: 'map', aspect_ratio: '16:9' })
    const background = generatedBackgroundAssetRef(String(res.asset_id || ''), String(res.url || res.image_url || ''))
    if (!background) throw new Error(t('requestFailed'))
    emit('applied', { background })
    toast.success(t('tacticalAiBackdropSuccess'))
  } catch (err) {
    toast.error(errorMessage(err) || t('tacticalAiBackdropNeedConfig'))
  } finally {
    generating.value = false
  }
}
</script>

<template>
  <button
    type="button"
    :disabled="disabled || generating"
    class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] hover:brightness-110 disabled:opacity-50 cursor-pointer"
    :title="t('tacticalAiBackdropBtn')"
    data-testid="tactical-ai-backdrop-btn"
    @click="generateBattlemapBackdrop"
  >
    <Sparkles class="h-3.5 w-3.5" :class="generating ? 'animate-spin' : ''" />
    <span class="hidden xl:inline">{{ generating ? t('generating') : t('tacticalAiBackdropBtn') }}</span>
  </button>
</template>
