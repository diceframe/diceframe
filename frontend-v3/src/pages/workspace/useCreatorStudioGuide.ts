import type { ContextualGuideStep } from '@/components/guide/guideTypes'
import { usePageGuide } from '@/components/guide/useGuidedTour'

const steps: ContextualGuideStep[] = [
  { id: 'header', titleKey: 'creatorStudioGuideHeaderTitle', bodyKey: 'creatorStudioGuideHeaderBody', target: '[data-guide-target="studio-header"]', placement: 'bottom' },
  { id: 'blueprint', titleKey: 'creatorStudioGuideBlueprintTitle', bodyKey: 'creatorStudioGuideBlueprintBody', target: '[data-guide-target="studio-blueprint"]', placement: 'right' },
  { id: 'workspace', titleKey: 'creatorStudioGuideWorkspaceTitle', bodyKey: 'creatorStudioGuideWorkspaceBody', target: '[data-guide-target="studio-workspace"]', placement: 'top' },
  { id: 'diagnostics', titleKey: 'creatorStudioGuideDiagnosticsTitle', bodyKey: 'creatorStudioGuideDiagnosticsBody', target: '[data-guide-target="studio-diagnostics"]', placement: 'top' },
  { id: 'copilot', titleKey: 'creatorStudioGuideCopilotTitle', bodyKey: 'creatorStudioGuideCopilotBody', target: '[data-guide-target="studio-copilot"]', placement: 'left' },
  { id: 'help', titleKey: 'createGuideHelpTitle', bodyKey: 'creatorStudioGuideHelpBody', target: '[data-guide-target="help-button"]', placement: 'bottom' },
]

export function useCreatorStudioGuide() {
  usePageGuide('creator-studio', steps, { delayMs: 650 })
}
