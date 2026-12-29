import { ApiError } from '@/api/apiError'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { modulesFeatureApi } from './api'

export function useModuleEnable() {
  const { t } = useAppLocale()
  const toast = useToastStore()

  return async (moduleId: string, isCurrent = () => true): Promise<boolean> => {
    try {
      await modulesFeatureApi.enable(moduleId)
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== 'mechanics_enable_confirmation_required') throw error
      if (!isCurrent()) return false
      const confirmed = await toast.confirm({
        title: t('pluginSandboxConfirmTitle'),
        content: t('pluginSandboxConfirmBody'),
        confirmText: t('pluginSandboxConfirmAction'),
      })
      if (!confirmed || !isCurrent()) return false
      await modulesFeatureApi.enable(moduleId, true)
    }
    return true
  }
}
