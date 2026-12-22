<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { HelpCircle } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { ContextualGuideStep } from '@/components/guide/guideTypes'
import { useGuidedTour } from '@/components/guide/useGuidedTour'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ step: number }>()
const emit = defineEmits<{ 'go-step1': [] }>()

const { t } = useAppLocale()
const tour = useGuidedTour()
const unregister = ref<(() => void) | null>(null)
const steps: ContextualGuideStep[] = [
  { id: 'modes', titleKey: 'createGuideModesTitle', bodyKey: 'createGuideModesBody', target: '[data-guide-target="create-mode-tabs"]', placement: 'bottom' },
  { id: 'stage', titleKey: 'createGuideStageTitle', bodyKey: 'createGuideStageBody', target: '[data-guide-target="create-world-fields"]', placement: 'top' },
  { id: 'rules', titleKey: 'createGuideRulesTitle', bodyKey: 'createGuideRulesBody', target: '[data-guide-target="create-rules"]', placement: 'top' },
  { id: 'lorebooks', titleKey: 'createGuideLorebooksTitle', bodyKey: 'createGuideLorebooksBody', target: '[data-guide-target="create-lorebooks"]', placement: 'top' },
  { id: 'help', titleKey: 'createGuideHelpTitle', bodyKey: 'createGuideHelpBody', target: '[data-guide-target="help-button"]', placement: 'bottom' },
]

function start() {
  if (props.step !== 1) emit('go-step1')
  void nextTick(() => tour.start('create'))
}

onMounted(() => {
  unregister.value = tour.register('create', steps)
})
onBeforeUnmount(() => {
  unregister.value?.()
  unregister.value = null
})
</script>

<template>
  <DfButton size="sm" variant="outline" data-testid="create-guide-start" @click="start">
    <HelpCircle class="h-4 w-4 text-[var(--accent-strong)]" />
    <span>{{ t('createGuideStart') }}</span>
  </DfButton>
</template>
