import type { ContextualGuideStep } from '@/components/guide/guideTypes'
import { usePageGuide } from '@/components/guide/useGuidedTour'

const steps: ContextualGuideStep[] = [
  { id: 'header', titleKey: 'playGuideHeaderTitle', bodyKey: 'playGuideHeaderBody', target: '[data-guide-target="play-header"]', placement: 'bottom' },
  { id: 'board', titleKey: 'playGuideBoardTitle', bodyKey: 'playGuideBoardBody', target: '[data-guide-target="play-board-toggle"]', placement: 'bottom' },
  { id: 'rail', titleKey: 'playGuideRailTitle', bodyKey: 'playGuideRailBody', target: '[data-guide-target="play-rail"]', placement: 'right' },
  { id: 'chronicle', titleKey: 'playGuideChronicleTitle', bodyKey: 'playGuideChronicleBody', target: '[data-guide-target="play-chronicle"]', placement: 'right' },
  { id: 'composer', titleKey: 'playGuideComposerTitle', bodyKey: 'playGuideComposerBody', target: '[data-guide-target="play-composer"]', placement: 'top' },
  { id: 'agent', titleKey: 'guideAgentTitle', bodyKey: 'guideAgentBody', target: '[data-guide-target="df-agent-launcher"]' },
  { id: 'help', titleKey: 'createGuideHelpTitle', bodyKey: 'createGuideHelpBody', target: '[data-guide-target="help-button"]', placement: 'bottom' },
]

export function usePlayPageGuide() {
  usePageGuide('play', steps, { delayMs: 650 })
}
