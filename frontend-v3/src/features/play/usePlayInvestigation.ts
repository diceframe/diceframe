import { computed, provide, watch, type InjectionKey, type Ref } from 'vue'
import type { PlayViewerQuery } from '@/api/modules/games'
import { useInvestigationEvidence } from './useInvestigationEvidence'
import { useInteractivePuzzles } from './useInteractivePuzzles'

export type PlaySidebarTab = 'character' | 'party' | 'scene' | 'investigation' | 'gm'

export const playEvidenceKey: InjectionKey<ReturnType<typeof useInvestigationEvidence>> = Symbol('playEvidence')
export const playPuzzlesKey: InjectionKey<ReturnType<typeof useInteractivePuzzles>> = Symbol('playPuzzles')

// One authorized projection per workspace, shared between the rail, round log and drawer.
export function providePlayInvestigation(props: {
  gameKey: string
  activeUserId: string
  authenticatedActorId?: string
  viewerQuery: PlayViewerQuery
  gameLog: readonly unknown[]
  tableTalkVersion: number
}, activeTab: Ref<PlaySidebarTab>, finale: Ref<boolean>) {
  const options = {
    gameKey: computed(() => props.gameKey),
    activeUserId: computed(() => props.activeUserId || props.authenticatedActorId),
    viewerQuery: computed(() => props.viewerQuery),
    refreshVersion: computed(() => [props.tableTalkVersion, props.gameLog.length].join('/')),
  }
  const evidence = useInvestigationEvidence(options)
  const puzzles = useInteractivePuzzles(options)
  provide(playEvidenceKey, evidence)
  provide(playPuzzlesKey, puzzles)
  const visible = computed(() => Boolean(evidence.items.value.length || puzzles.puzzles.value.length || finale.value))
  watch(visible, show => {
    if (!show && activeTab.value === 'investigation') activeTab.value = 'character'
  }, { immediate: true })
  watch(activeTab, tab => {
    if (tab !== 'investigation') {
      evidence.clearShareState()
      puzzles.epilogueOpen.value = false
    }
  })
  return visible
}
