import type { PlaySidebarTab } from '@/features/play/usePlayInvestigation'
import type { ComputedRef, Ref } from 'vue'
import { catalogApi, gamesApi } from '@/api/endpoints'
import { activePeerGameClient } from '@/peer/game/bridge'
import { errorMessage, setCurrentGameKey } from '@/api/client'
import type { GameDetail, LogEntry, PlayerSeat, PrivateMessage, RuleSummary } from '@/api/types'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { GameRefreshScope } from '@/composables/gameSse'
import { playDeepApi, type JsonRecord } from '@/features/rulesets/api'
import { requestTravelRefresh } from '@/features/map/travelRefresh'
import { getSavedPlayUserId, setSavedPlayUserId } from '@/lib/ruleDisplay'
import {
  applySectionOutcome,
  extractPendingAdventureChoice,
  isOptimisticActionSubmitted,
  isRoomPasswordError,
  loadGroupedRoundImages,
  loadSceneBackdropUrl,
  logSnapshotFingerprint,
  resolveActiveSeatUid,
  settleSection,
  type InlineAdventureChoice,
} from './playAdventureHelpers'
import {
  canApplyDomainSeq,
  createDomainSeqTracker,
  detailNeedsPairedLogSync,
  invalidateDomainTracker,
  issueDomainSeq,
  latestCommittedLogRound,
  logAdvancedAheadOfDetail,
  markDomainApplied,
} from './playLoadSync'
import type { OptimisticPlayAction } from './usePlayActions'

export interface PlayGameLoaderDeps {
  gameKey: ComputedRef<string>
  viewerQuery: ComputedRef<PlayViewerQuery>
  routeQuery: ComputedRef<{ user?: unknown; share?: unknown }>
  game: Ref<GameDetail | null>
  rulesList: Ref<RuleSummary[]>
  players: Ref<PlayerSeat[]>
  activeUserId: Ref<string>
  contextUserId?: Ref<string>
  npcs: Ref<Array<Record<string, unknown>>>
  ruleAttrs: Ref<Array<Record<string, unknown>>>
  ruleMeta?: Ref<Record<string, unknown> | null>
  gameLog: Ref<LogEntry[]>
  logTotal?: Ref<number>
  logPage?: Ref<number>
  loadingOlderLog?: Ref<boolean>
  checkReveals: Ref<Record<string, unknown>>
  logDiceRevealMode: Ref<string>
  privateMessages: Ref<PrivateMessage[]>
  sceneBackdropUrl: Ref<string>
  roundImages: Ref<Record<number, string[]>>
  adventureChoice: Ref<InlineAdventureChoice | null>
  onAdventurePayload?: (raw: JsonRecord | null) => void
  loading: Ref<boolean>
  loadError: Ref<string>
  submitting: Ref<boolean>
  optimisticAction: Ref<OptimisticPlayAction | null>
  isPreview: Ref<boolean>
  delegate: Ref<boolean>
  activeTab: Ref<PlaySidebarTab>
  sidebarOpen: Ref<boolean>
  mobileDrawerOpen: Ref<boolean>
  tableTalkVersion: Ref<number>
  unreadTableTalk: Ref<number>
  roomPasswordMode: Ref<'verify' | 'manage'>
  roomPasswordOpen: Ref<boolean>
  clearLiveNarration: () => void
  loadGameplay: (targetKey?: string) => Promise<void>
  notifyError: (message: string) => void
  api?: {
    detail: typeof gamesApi.detail
    characters: typeof gamesApi.characters
    log: typeof gamesApi.log
    privateLog: typeof gamesApi.privateLog
    playerContext: typeof gamesApi.playerContext
    rules: typeof catalogApi.rules
    claimGm: typeof playDeepApi.claimGm
    adventure: typeof playDeepApi.adventure
  }
}

/**
 * Coordinates PlayPage domain refreshes with monotonic per-domain sequence
 * guards and paired `detail` + `log` reconciliation across turn boundaries so
 * narrow SSE events or straddling HTTP responses never tear active-round cards
 * away from the committed chronicle.
 */
export function usePlayGameLoader(deps: PlayGameLoaderDeps) {
  let loadEpoch = 0
  const domainSeq = createDomainSeqTracker()

  const endpoints = deps.api || {
    detail: gamesApi.detail,
    characters: gamesApi.characters,
    log: gamesApi.log,
    privateLog: gamesApi.privateLog,
    playerContext: gamesApi.playerContext,
    rules: catalogApi.rules,
    claimGm: playDeepApi.claimGm,
    adventure: playDeepApi.adventure,
  }

  const LOG_PER_PAGE = 50

  function mergeLogEntries(older: LogEntry[], newer: LogEntry[]): LogEntry[] {
    if (!older.length) return newer
    const seenRounds = new Set(newer.map((e, i) => (e.round !== undefined ? `r:${e.round}` : `i:${i}`)))
    const kept = older.filter((e, i) => !seenRounds.has(e.round !== undefined ? `r:${e.round}` : `old:${i}`))
    return [...kept, ...newer]
  }

  function invalidatePendingLoads() {
    loadEpoch += 1
    invalidateDomainTracker(domainSeq)
  }

  async function loadOlderLog() {
    if (!deps.gameKey.value || !deps.logPage || !deps.logTotal || deps.loadingOlderLog?.value) return
    if (deps.gameLog.value.length >= deps.logTotal.value) return
    const targetKey = deps.gameKey.value
    const epoch = loadEpoch
    const nextPage = deps.logPage.value + 1
    if (deps.loadingOlderLog) deps.loadingOlderLog.value = true
    try {
      const res = await endpoints.log(targetKey, nextPage, LOG_PER_PAGE)
      if (targetKey !== deps.gameKey.value || epoch !== loadEpoch) return
      const olderEntries = res.log || []
      if (olderEntries.length) {
        deps.gameLog.value = mergeLogEntries(olderEntries, deps.gameLog.value)
        deps.logPage.value = nextPage
      }
      if (typeof res.total === 'number') deps.logTotal.value = res.total
    } catch (err) {
      if (targetKey === deps.gameKey.value && epoch === loadEpoch) {
        deps.notifyError(errorMessage(err))
      }
    } finally {
      if (deps.loadingOlderLog && targetKey === deps.gameKey.value && epoch === loadEpoch) {
        deps.loadingOlderLog.value = false
      }
    }
  }

  async function loadGame(scope?: GameRefreshScope[], syncRetry = false) {
    if (!deps.gameKey.value) {
      deps.game.value = null
      deps.players.value = []
      deps.npcs.value = []
      deps.ruleAttrs.value = []
      if (deps.ruleMeta) deps.ruleMeta.value = null
      deps.gameLog.value = []
      deps.privateMessages.value = []
      deps.loading.value = false
      return
    }
    const full = !scope || scope.length === 0
    const want = (s: GameRefreshScope) => full || scope.includes(s)
    if (want('tableTalk')) {
      deps.tableTalkVersion.value += 1
      if (!full && !(deps.activeTab.value === 'party' && (deps.sidebarOpen.value || deps.mobileDrawerOpen.value))) {
        deps.unreadTableTalk.value += 1
      }
    }
    const epoch = full ? ++loadEpoch : loadEpoch
    const dSeq = want('detail') ? issueDomainSeq(domainSeq, 'detail') : 0
    const pSeq = want('players') ? issueDomainSeq(domainSeq, 'players') : 0
    const lSeq = want('log') ? issueDomainSeq(domainSeq, 'log') : 0
    const prSeq = want('private') ? issueDomainSeq(domainSeq, 'private') : 0
    const targetKey = deps.gameKey.value
    setCurrentGameKey(targetKey)
    if (full && !deps.game.value) {
      deps.loading.value = true
      deps.loadError.value = ''
    }
    try {
      const [d, charsOutcome, logOutcome, privateOutcome, rulesOutcome, contextOutcome] = await Promise.all([
        want('detail') ? endpoints.detail(targetKey) : Promise.resolve(null),
        want('players') ? settleSection(endpoints.characters(targetKey)) : Promise.resolve(null),
        want('log') ? settleSection(endpoints.log(targetKey)) : Promise.resolve(null),
        want('private') ? settleSection(endpoints.privateLog(targetKey)) : Promise.resolve(null),
        full && !deps.rulesList.value.length ? settleSection(endpoints.rules()) : Promise.resolve(null),
        full ? settleSection(endpoints.playerContext(targetKey, deps.viewerQuery.value)) : Promise.resolve(null),
      ])
      if (targetKey !== deps.gameKey.value || (full && epoch !== loadEpoch)) return

      let effectiveLogOutcome = logOutcome
      let effectiveLSeq = lSeq
      let logFetched = Boolean(effectiveLSeq > 0 && effectiveLogOutcome?.ok)
      let detailBlocked = false
      const sectionErrors: unknown[] = []
      if (d && canApplyDomainSeq(domainSeq, 'detail', dSeq) && !syncRetry) {
        const candidateLog = logFetched && effectiveLogOutcome?.ok
          ? (effectiveLogOutcome.value.log || [])
          : deps.gameLog.value
        if (detailNeedsPairedLogSync(deps.game.value, d, candidateLog, logFetched)) {
          const catchupLSeq = issueDomainSeq(domainSeq, 'log')
          const catchupOutcome = await settleSection(endpoints.log(targetKey))
          if (targetKey !== deps.gameKey.value || (full && epoch !== loadEpoch)) return
          if (catchupOutcome.ok) {
            if (canApplyDomainSeq(domainSeq, 'detail', dSeq)) {
              effectiveLogOutcome = catchupOutcome
              effectiveLSeq = catchupLSeq
              logFetched = true
            }
          } else {
            // Fail closed: do not commit a newer-round `detail` (or stale log) when
            // paired log catch-up failed, and surface the error normally.
            detailBlocked = true
            effectiveLogOutcome = null
            effectiveLSeq = 0
            sectionErrors.push(catchupOutcome.error)
          }
        }
      }

      applySectionOutcome(rulesOutcome, (rls) => { deps.rulesList.value = rls.rules || [] }, sectionErrors)
      applySectionOutcome(contextOutcome, (pctx) => {
        deps.isPreview.value = Boolean(pctx.preview)
        if (pctx.delegate) deps.delegate.value = true
        if (deps.contextUserId && typeof pctx.user_id === 'string') {
          deps.contextUserId.value = pctx.user_id
        }
      }, sectionErrors)

      if (!detailBlocked && d && canApplyDomainSeq(domainSeq, 'detail', dSeq)) {
        markDomainApplied(domainSeq, 'detail', dSeq)
        deps.game.value = d
        if (isOptimisticActionSubmitted(d, deps.optimisticAction.value)) deps.optimisticAction.value = null
        const backdropSeq = dSeq
        loadSceneBackdropUrl(targetKey, d, (url) => {
          if (targetKey === deps.gameKey.value && backdropSeq === domainSeq.applied.detail) {
            deps.sceneBackdropUrl.value = url
          }
        })
      }

      if (canApplyDomainSeq(domainSeq, 'players', pSeq)) {
        applySectionOutcome(charsOutcome, (chars) => {
          markDomainApplied(domainSeq, 'players', pSeq)
          deps.players.value = chars.players || []
          deps.npcs.value = chars.npcs || []
          if (Array.isArray(chars.rule_attrs)) deps.ruleAttrs.value = chars.rule_attrs
          if (deps.ruleMeta && chars.rule_meta && typeof chars.rule_meta === 'object') {
            deps.ruleMeta.value = chars.rule_meta
          }
          const resolvedUid = resolveActiveSeatUid(
            deps.players.value,
            [
              deps.activeUserId.value,
              String(deps.routeQuery.value.user || ''),
              String(deps.game.value?.viewer?.uid || ''),
              String(deps.contextUserId?.value || ''),
              getSavedPlayUserId(targetKey),
            ],
          )
          if (resolvedUid) {
            deps.activeUserId.value = resolvedUid
            setSavedPlayUserId(targetKey, resolvedUid)
          }
        }, sectionErrors)
      }

      let logApplied = false
      if (canApplyDomainSeq(domainSeq, 'log', effectiveLSeq)) {
        applySectionOutcome(effectiveLogOutcome, (lg) => {
          markDomainApplied(domainSeq, 'log', effectiveLSeq)
          logApplied = true
          const pageOne = lg.log || []
          const pageOneRounds = pageOne
            .map(e => Number(e.round))
            .filter(r => Number.isFinite(r))
          const firstPageOneRound = pageOneRounds.length ? Math.min(...pageOneRounds) : Number.POSITIVE_INFINITY
          const preservedOlder = deps.logPage && deps.logPage.value > 1
            ? deps.gameLog.value.filter(e => e.round !== undefined && Number(e.round) < firstPageOneRound)
            : []
          const nextLog = preservedOlder.length ? mergeLogEntries(preservedOlder, pageOne) : pageOne
          const logChanged = logSnapshotFingerprint(nextLog) !== logSnapshotFingerprint(deps.gameLog.value)
          deps.gameLog.value = nextLog
          if (deps.logTotal) {
            deps.logTotal.value = typeof lg.total === 'number' ? lg.total : Math.max(nextLog.length, deps.logTotal.value)
          }
          deps.checkReveals.value = lg.check_reveals || {}
          deps.logDiceRevealMode.value = String(lg.dice_reveal_mode || '')
          const activelyJudging = deps.submitting.value || deps.game.value?.state === 'active_judgment'
          if (logChanged || !activelyJudging) {
            deps.clearLiveNarration()
            const optRound = deps.optimisticAction.value?.round_number
            if (logChanged && (!optRound || latestCommittedLogRound(nextLog) >= optRound)) {
              deps.optimisticAction.value = null
            }
          }
        }, sectionErrors)
      }

      if (logApplied && !syncRetry && logAdvancedAheadOfDetail(deps.game.value, deps.gameLog.value)) {
        await loadGame(['detail', 'players'], true)
      }

      if (canApplyDomainSeq(domainSeq, 'private', prSeq)) {
        applySectionOutcome(privateOutcome, (pl) => {
          markDomainApplied(domainSeq, 'private', prSeq)
          deps.privateMessages.value = pl.messages || pl.private_log || pl.entries || []
        }, sectionErrors)
      }

      if (sectionErrors.length) {
        if (sectionErrors.some(isRoomPasswordError)) {
          deps.roomPasswordMode.value = 'verify'
          deps.roomPasswordOpen.value = true
        } else {
          deps.notifyError(errorMessage(sectionErrors[0]))
        }
      }
      if (want('gameplay')) void deps.loadGameplay(targetKey)
      if (want('travel')) requestTravelRefresh()
      const currentGame = deps.game.value as unknown as JsonRecord | null
      const hasBoundAdventure = Boolean(
        currentGame?.adventure_id
        || currentGame?.adventure
        || currentGame?.play_mode === 'adventure'
        || currentGame?.play_mode === 'gal'
        || currentGame?.ui_view === 'gal',
      )
      const shouldSyncAdventure = full || (hasBoundAdventure && (want('detail') || want('log')))
      if (full) {
        void loadGroupedRoundImages(targetKey, () => epoch === loadEpoch).then((grouped) => {
          if (grouped) deps.roundImages.value = grouped
        })
        if (!deps.routeQuery.value.user && !deps.routeQuery.value.share && !activePeerGameClient()) {
          void endpoints.claimGm(targetKey).catch(() => {})
        }
      }
      if (shouldSyncAdventure) {
        void endpoints.adventure(targetKey)
          .then((res) => {
            if (epoch !== loadEpoch || targetKey !== deps.gameKey.value) return
            deps.adventureChoice.value = extractPendingAdventureChoice(res)
            deps.onAdventurePayload?.(res)
          })
          .catch(() => {
            if (epoch !== loadEpoch || targetKey !== deps.gameKey.value) return
            deps.adventureChoice.value = null
            deps.onAdventurePayload?.(null)
          })
      }
    } catch (err) {
      if (epoch !== loadEpoch || targetKey !== deps.gameKey.value) return
      if (isRoomPasswordError(err)) {
        deps.roomPasswordMode.value = 'verify'
        deps.roomPasswordOpen.value = true
      }
      if (full) {
        invalidateDomainTracker(domainSeq)
        deps.loadError.value = errorMessage(err)
        deps.game.value = null
      } else {
        deps.notifyError(errorMessage(err))
      }
    } finally {
      if (full && epoch === loadEpoch) deps.loading.value = false
    }
  }

  return {
    loadGame,
    loadOlderLog,
    invalidatePendingLoads,
  }
}
