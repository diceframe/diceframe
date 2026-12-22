import type { ContextualGuideStep } from '@/components/guide/guideTypes'
import { usePageGuide } from '@/components/guide/useGuidedTour'

const steps: ContextualGuideStep[] = [
  { id: 'modes', titleKey: 'createGuideModesTitle', bodyKey: 'createGuideModesBody', target: '[data-guide-target="create-mode-tabs"]', placement: 'bottom' },
  { id: 'stage', titleKey: 'createGuideStageTitle', bodyKey: 'createGuideStageBody', target: '[data-guide-target="create-world-fields"]', placement: 'top' },
  { id: 'rules', titleKey: 'createGuideRulesTitle', bodyKey: 'createGuideRulesBody', target: '[data-guide-target="create-rules"]', placement: 'top' },
  { id: 'lorebooks', titleKey: 'createGuideLorebooksTitle', bodyKey: 'createGuideLorebooksBody', target: '[data-guide-target="create-lorebooks"]', placement: 'top' },
  { id: 'agent', titleKey: 'guideAgentTitle', bodyKey: 'guideAgentBody', target: '[data-guide-target="df-agent-launcher"]' },
  { id: 'help', titleKey: 'createGuideHelpTitle', bodyKey: 'createGuideHelpBody', target: '[data-guide-target="help-button"]', placement: 'bottom' },
]

export function useCreatePageGuide() {
  usePageGuide('create', steps, { delayMs: 650 })
}
