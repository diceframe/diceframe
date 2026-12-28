import { watch } from 'vue'
import type { ContextualGuideStep } from '@/components/guide/guideTypes'
import { registerPageGuide } from '@/components/guide/useGuidedTour'

export type HandoffGuideTab = 'files' | 'peers' | 'webdav' | 'backup'

const TAB_GUIDE_KEYS: Record<HandoffGuideTab, { titleKey: string; bodyKey: string }> = {
  files: { titleKey: 'handoffGuideFilesTitle', bodyKey: 'handoffGuideFilesBody' },
  peers: { titleKey: 'handoffGuidePeersTitle', bodyKey: 'handoffGuidePeersBody' },
  webdav: { titleKey: 'handoffGuideWebdavTitle', bodyKey: 'handoffGuideWebdavBody' },
  backup: { titleKey: 'handoffGuideBackupTitle', bodyKey: 'handoffGuideBackupBody' },
}

export function useHandoffPageGuide(getTab: () => HandoffGuideTab, isAvailable: () => boolean) {
  watch(isAvailable, (available, _previous, onCleanup) => {
    if (!available) return
    onCleanup(registerPageGuide('settings-handoff', (): ContextualGuideStep[] => {
      const tab = getTab()
      const tabGuide = TAB_GUIDE_KEYS[tab] || TAB_GUIDE_KEYS.files
      return [
        {
          id: 'tabs',
          titleKey: 'handoffGuideTabsTitle',
          bodyKey: 'handoffGuideTabsBody',
          target: '[data-guide-target="handoff-tabs"]',
          placement: 'bottom',
        },
        {
          id: 'panel',
          titleKey: tabGuide.titleKey,
          bodyKey: tabGuide.bodyKey,
          target: `[data-guide-target="handoff-panel-${tab}"]`,
          placement: 'top',
        },
        {
          id: 'help',
          titleKey: 'createGuideHelpTitle',
          bodyKey: 'createGuideHelpBody',
          target: '[data-guide-target="help-button"]',
          placement: 'bottom',
        },
      ]
    }))
  }, { flush: 'post' })
}
