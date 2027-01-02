import { inject, type InjectionKey } from 'vue'
import type { useWorkbenchSourceAuthoring } from '@/composables/useWorkbenchSourceAuthoring'

export const SOURCE_AUTHORING_KEY: InjectionKey<ReturnType<typeof useWorkbenchSourceAuthoring>> =
  Symbol('workbench-source-authoring')

export function useSourceAuthoring() {
  const authoring = inject(SOURCE_AUTHORING_KEY)
  if (!authoring) throw new Error('Source authoring context is required')
  return authoring
}
