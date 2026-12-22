import type { ContextualGuideStep } from '@/components/guide/guideTypes'
import { usePageGuide } from '@/components/guide/useGuidedTour'

const steps: ContextualGuideStep[] = [
  { id: 'actions', titleKey: 'loreGuideActionsTitle', bodyKey: 'loreGuideActionsBody', target: '[data-guide-target="lore-actions"]', placement: 'bottom' },
  { id: 'context', titleKey: 'loreGuideContextTitle', bodyKey: 'loreGuideContextBody', target: '[data-guide-target="lore-context"]', placement: 'bottom' },
  { id: 'filters', titleKey: 'loreGuideFiltersTitle', bodyKey: 'loreGuideFiltersBody', target: '[data-guide-target="lore-filters"]', placement: 'bottom' },
  { id: 'entries', titleKey: 'loreGuideEntriesTitle', bodyKey: 'loreGuideEntriesBody', target: '[data-guide-target="lore-entries"]', placement: 'right' },
  { id: 'editor', titleKey: 'loreGuideEditorTitle', bodyKey: 'loreGuideEditorBody', target: '[data-guide-target="lore-editor"]', placement: 'left' },
  { id: 'agent', titleKey: 'guideAgentTitle', bodyKey: 'guideAgentBody', target: '[data-guide-target="df-agent-launcher"]' },
  { id: 'help', titleKey: 'createGuideHelpTitle', bodyKey: 'createGuideHelpBody', target: '[data-guide-target="help-button"]', placement: 'bottom' },
]

export function useLorebookPageGuide() {
  usePageGuide('lorebook', steps, { delayMs: 650 })
}
