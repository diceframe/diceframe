import { inject, type InjectionKey } from 'vue'
import type { WizardApi } from './useNewTownWizard'

export const WIZARD_CONTEXT_KEY: InjectionKey<WizardApi> = Symbol('town-wizard')

export function useWizardContext(): WizardApi {
  const context = inject(WIZARD_CONTEXT_KEY)
  if (!context) {
    throw new Error('useWizardContext must be used within NewTownWizardModal')
  }
  return context
}
