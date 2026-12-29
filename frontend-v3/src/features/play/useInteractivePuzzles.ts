import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { ApiError } from '@/api/apiError'
import type { PlayViewerQuery } from '@/api/modules/games'
import {
  stageDApi,
  type InteractivePuzzleView,
  type PersonalEpilogueDossier,
} from '@/api/modules/stageD'

function parseMatchingAnswer(raw: string): Record<string, string> {
  const trimmed = raw.trim()
  if (trimmed.startsWith('{')) {
    try {
      const parsed = JSON.parse(trimmed)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        const out: Record<string, string> = {}
        for (const [k, v] of Object.entries(parsed)) {
          const ck = String(k).trim()
          const cv = String(v ?? '').trim()
          if (ck) out[ck] = cv
        }
        return out
      }
    } catch {
      // Fall through to key=value / key:value parsing.
    }
  }
  const pairs: Record<string, string> = {}
  for (const part of trimmed.split(/[,\n;]/)) {
    const seg = part.trim()
    if (!seg) continue
    const sepIdx = seg.includes('=') ? seg.indexOf('=') : seg.indexOf(':')
    if (sepIdx <= 0) continue
    const key = seg.slice(0, sepIdx).trim()
    const val = seg.slice(sepIdx + 1).trim()
    if (key) pairs[key] = val
  }
  return pairs
}

export function useInteractivePuzzles(options: {
  gameKey: Ref<string>
  activeUserId?: Ref<string | undefined>
  viewerQuery?: Ref<PlayViewerQuery | undefined>
  refreshVersion?: Ref<number | string | undefined>
}) {
  const puzzles = ref<InteractivePuzzleView[]>([])
  const answerDrafts = ref<Record<string, string>>({})
  const feedbackById = ref<Record<string, 'solved' | 'wrong' | 'locked' | 'error'>>({})
  const busyId = ref('')
  const epilogueOpen = ref(false)
  const epilogueData = ref<PersonalEpilogueDossier | null>(null)
  const epilogueBusy = ref(false)

  let contextEpoch = 0
  let fetchSeq = 0
  let unmounted = false

  async function refresh() {
    const gk = options.gameKey.value
    if (!gk) {
      puzzles.value = []
      return
    }
    const myCtx = contextEpoch
    const myFetch = ++fetchSeq
    try {
      const res = await stageDApi.getPuzzles(gk, options.viewerQuery?.value)
      if (unmounted || myCtx !== contextEpoch || myFetch !== fetchSeq) return
      puzzles.value = Array.isArray(res.puzzles) ? res.puzzles : []
    } catch {
      if (unmounted || myCtx !== contextEpoch || myFetch !== fetchSeq) return
      puzzles.value = []
    }
  }

  async function submitAnswer(puzzle: InteractivePuzzleView) {
    const gk = options.gameKey.value
    const raw = (answerDrafts.value[puzzle.puzzle_id] || '').trim()
    if (!gk || !raw || busyId.value) return
    const myCtx = contextEpoch
    busyId.value = puzzle.puzzle_id
    try {
      let payload: unknown = raw
      if (puzzle.kind === 'ordering' || puzzle.kind === 'clue_synthesis') {
        payload = raw.split(',').map(s => s.trim()).filter(Boolean)
      } else if (puzzle.kind === 'matching') {
        payload = parseMatchingAnswer(raw)
      }
      const res = await stageDApi.attemptPuzzle(gk, puzzle.puzzle_id, payload, options.viewerQuery?.value)
      if (unmounted || myCtx !== contextEpoch) return
      if (res.solved) {
        feedbackById.value = { ...feedbackById.value, [puzzle.puzzle_id]: 'solved' }
        answerDrafts.value = { ...answerDrafts.value, [puzzle.puzzle_id]: '' }
      } else if (res.status === 'locked' || res.reason === 'puzzle_locked') {
        feedbackById.value = { ...feedbackById.value, [puzzle.puzzle_id]: 'locked' }
      } else {
        feedbackById.value = { ...feedbackById.value, [puzzle.puzzle_id]: 'wrong' }
      }
      await refresh()
    } catch (err) {
      if (!unmounted && myCtx === contextEpoch) {
        const isLocked = err instanceof ApiError && err.code === 'puzzle_locked'
        feedbackById.value = { ...feedbackById.value, [puzzle.puzzle_id]: isLocked ? 'locked' : 'error' }
        await refresh()
      }
    } finally {
      if (!unmounted && myCtx === contextEpoch) busyId.value = ''
    }
  }

  async function openPersonalEpilogue() {
    const gk = options.gameKey.value
    if (!gk || epilogueBusy.value) return
    const myCtx = contextEpoch
    epilogueBusy.value = true
    try {
      const res = await stageDApi.getPersonalEpilogue(gk, options.viewerQuery?.value)
      if (!unmounted && myCtx === contextEpoch && res.ok) {
        epilogueData.value = res.epilogue
        epilogueOpen.value = true
      }
    } catch {
      // Ignore cleanly on unauthorized or transient failure.
    } finally {
      if (!unmounted && myCtx === contextEpoch) epilogueBusy.value = false
    }
  }

  watch(
    [
      options.gameKey, () => options.activeUserId?.value, () => options.viewerQuery?.value?.user,
      () => options.viewerQuery?.value?.share, () => options.viewerQuery?.value?.delegate,
    ],
    () => {
      contextEpoch += 1
      fetchSeq += 1
      puzzles.value = []
      answerDrafts.value = {}
      feedbackById.value = {}
      busyId.value = ''
      epilogueOpen.value = false
      epilogueData.value = null
      epilogueBusy.value = false
      void refresh()
    },
    { immediate: true },
  )

  watch(
    () => options.refreshVersion?.value,
    (n, p) => {
      if (n !== undefined && n !== p) void refresh()
    },
  )

  onBeforeUnmount(() => {
    unmounted = true
    contextEpoch += 1
    fetchSeq += 1
  })

  return {
    puzzles,
    answerDrafts,
    feedbackById,
    busyId,
    epilogueOpen,
    epilogueData,
    epilogueBusy,
    refresh,
    submitAnswer,
    openPersonalEpilogue,
  }
}
