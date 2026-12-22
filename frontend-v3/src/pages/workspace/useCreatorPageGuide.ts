import type { ContextualGuideStep } from '@/components/guide/guideTypes'
import { usePageGuide } from '@/components/guide/useGuidedTour'

const steps: ContextualGuideStep[] = [
  { id: 'actions', titleKey: 'creatorGuideActionsTitle', bodyKey: 'creatorGuideActionsBody', target: '[data-guide-target="creator-actions"]', placement: 'bottom' },
  { id: 'hero', titleKey: 'creatorGuideHeroTitle', bodyKey: 'creatorGuideHeroBody', target: '[data-guide-target="creator-hero"]', placement: 'bottom' },
  { id: 'projects', titleKey: 'creatorGuideProjectsTitle', bodyKey: 'creatorGuideProjectsBody', target: '[data-guide-target="creator-projects"]', placement: 'top' },
  { id: 'agent', titleKey: 'guideAgentTitle', bodyKey: 'guideAgentBody', target: '[data-guide-target="df-agent-launcher"]' },
  { id: 'help', titleKey: 'createGuideHelpTitle', bodyKey: 'createGuideHelpBody', target: '[data-guide-target="help-button"]', placement: 'bottom' },
]

export function useCreatorPageGuide() {
  usePageGuide('creator', steps, { delayMs: 650 })
}
