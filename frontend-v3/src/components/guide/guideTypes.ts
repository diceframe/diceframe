export interface ContextualGuideStep {
  id: string
  titleKey: string
  bodyKey: string
  target?: string
  placement?: 'top' | 'bottom' | 'left' | 'right'
}
