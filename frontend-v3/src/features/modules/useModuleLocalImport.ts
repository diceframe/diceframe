import { computed, ref, shallowRef, watch } from 'vue'
import { modulesFeatureApi } from './api'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useModuleEnable } from './useModuleEnable'
import { useToastStore } from '@/stores/useToastStore'

export function useModuleLocalImport(options: { onImported: () => Promise<void> | void }) {
  const { t } = useAppLocale()
  const toast = useToastStore()
  const enableModule = useModuleEnable()
  const importOpen = ref(false)
  const importFile = shallowRef<File | null>(null)
  const importPreview = ref<{ blockers: string[]; warnings: string[] } | null>(null)
  const importBusy = ref(false)
  let previewSeq = 0
  let previewForFile: File | null = null
  let previewForSeq = 0
  const canCommitImport = computed(() => Boolean(
    importFile.value
    && importPreview.value
    && previewForFile === importFile.value
    && previewForSeq === previewSeq
    && !importPreview.value.blockers.length
    && !importBusy.value,
  ))

  async function onPickPackage(file: File | null) {
    const seq = ++previewSeq
    importFile.value = file
    importPreview.value = null
    previewForFile = null
    previewForSeq = 0
    if (!file) {
      importBusy.value = false
      return
    }
    importBusy.value = true
    try {
      const form = new FormData()
      form.append('file', file)
      const res = await modulesFeatureApi.previewImport(form)
      if (seq !== previewSeq || importFile.value !== file) return
      importPreview.value = { blockers: res.blockers || [], warnings: res.warnings || [] }
      previewForFile = file
      previewForSeq = seq
    } catch (err) {
      if (seq === previewSeq && importFile.value === file) toast.error(errorMessage(err))
    } finally {
      if (seq === previewSeq && importFile.value === file) importBusy.value = false
    }
  }

  async function commitLocalPackage() {
    if (!canCommitImport.value || !importFile.value) return
    const file = importFile.value
    importBusy.value = true
    try {
      const form = new FormData()
      form.append('file', file)
      const res = await modulesFeatureApi.importPackage(form)
      importOpen.value = false
      importFile.value = null
      importPreview.value = null
      previewForFile = null
      previewForSeq = 0
      if (res.id && res.enabled === false) {
        const enableNow = await toast.confirm({ title: res.name || res.id, content: t('modInstallEnablePrompt', { name: res.name || res.id }) })
        if (enableNow) await enableModule(res.id)
      }
      toast.success(t('importSuccess'))
      await options.onImported()
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      importBusy.value = false
    }
  }

  watch(importOpen, (open) => {
    if (open) return
    previewSeq += 1
    importFile.value = null
    importPreview.value = null
    previewForFile = null
    previewForSeq = 0
    importBusy.value = false
  })

  return {
    importOpen,
    importFile,
    importPreview,
    importBusy,
    canCommitImport,
    onPickPackage,
    commitLocalPackage,
  }
}
