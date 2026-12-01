import { computed, ref, type ComputedRef, type Ref } from 'vue'
import type { Router } from 'vue-router'
import { api, errorMessage as apiErrorMessage } from '@/api/client'
import type {
  CharacterCard,
  CharacterCardsResponse,
  CharacterPortrait,
  GameDetail,
  Player,
  RuleMeta,
} from '@/api/types'
import type { PlaySessionLifecycle } from '@/features/play/usePlaySessionLifecycle'
import { isAbortError } from '@/utils/abort'
import { cardAdoptionLocked, characterCardNeedsConversion } from '@/utils/characterCards'

export interface PlaySeatActionsOptions {
  session: PlaySessionLifecycle
  router: Router
  currentGame: Ref<string>
  detail: Ref<GameDetail | null>
  players: Ref<Player[]>
  player: ComputedRef<Player | undefined>
  isGm: ComputedRef<boolean> | Ref<boolean>
  actorId: ComputedRef<string>
  ruleMeta: Ref<RuleMeta>
  preview: Ref<boolean>
  delegate: Ref<boolean>
  hasRulesAwareCharacters: ComputedRef<boolean>
  ensureSettingsLoaded: () => Promise<void>
  refreshGame: (silent?: boolean) => Promise<boolean | undefined>
  t: (key: string, params?: Record<string, string | number>) => string
  formatError: (error: unknown) => string
  confirm: (options: {
    title: string
    content: string
    positiveText: string
    negativeText?: string
    type?: 'warning' | 'error' | 'info'
  }) => Promise<boolean>
  toast: {
    success: (message: string) => void
    error: (message: string) => void
    warning: (message: string) => void
  }
}

export function usePlaySeatActions(options: PlaySeatActionsOptions) {
  const {
    session,
    router,
    currentGame,
    detail,
    players,
    player,
    isGm,
    actorId,
    ruleMeta,
    preview,
    delegate,
    hasRulesAwareCharacters,
    ensureSettingsLoaded,
    refreshGame,
    t,
    formatError,
    confirm,
    toast,
  } = options

  const cards = ref<CharacterCard[]>([])
  const showCards = ref(false)
  // 邀请/接管二维码弹窗：title 非空即展示，关闭时置空。链接由弹窗自己按选中的
  // 可达地址算（见 InviteQrModal），这里只交代给谁开、开哪一局。
  const inviteTitle = ref('')
  const inviteHint = ref('')
  const inviteSeatToken = ref('')
  /** 正在把某个席位交给 AI：服务器可能正在为它生成探索行动。 */
  const hostingUid = ref('')
  const showPortraitEditor = ref(false)
  const portraitDraft = ref<CharacterPortrait | null>()
  const portraitBusy = ref(false)
  // 本次会话里 GM 已拿到的接管凭证（只在内存里）：再次打开同一席位的链接直接复用，
  // 不会因为多点一次就把玩家踢下线。
  const takeoverTokens = new Map<string, string>()
  const controlLinkBusyUid = ref('')

  const adoptLocked = computed(() => cardAdoptionLocked(
    players.value.find(item => item.user_id === actorId.value),
    { isGm: isGm.value, delegate: delegate.value },
  ))

  const canEditOwnPortrait = computed(() => Boolean(
    actorId.value
    && player.value?.user_id === actorId.value
    && (!preview.value || delegate.value),
  ))

  session.onSessionChange(() => {
    showCards.value = false
    cards.value = []
    inviteTitle.value = ''
    inviteHint.value = ''
    inviteSeatToken.value = ''
    hostingUid.value = ''
    showPortraitEditor.value = false
    portraitDraft.value = null
    portraitBusy.value = false
    controlLinkBusyUid.value = ''
  })

  function openPortraitEditor() {
    if (!canEditOwnPortrait.value || !player.value) return
    const current = player.value.character_sheet?.portrait
    portraitDraft.value = current ? { ...current } : null
    showPortraitEditor.value = true
  }

  async function savePortrait() {
    if (!canEditOwnPortrait.value || !actorId.value) return
    const targetActor = actorId.value
    const rulesAware = hasRulesAwareCharacters.value
    await session.runExclusive(`portrait:${targetActor}`, async (snap) => {
      portraitBusy.value = true
      try {
        const suffix = rulesAware ? '/profile' : ''
        await api(`/games/${encodeURIComponent(snap.gameKey)}/character/${encodeURIComponent(targetActor)}${suffix}`, {
          method: rulesAware ? 'PATCH' : 'PUT',
          body: JSON.stringify({ portrait: portraitDraft.value ? { ...portraitDraft.value } : null }),
          signal: snap.signal,
        })
        if (!snap.isCurrent()) return
        await refreshGame(true)
        if (!snap.isCurrent()) return
        showPortraitEditor.value = false
        toast.success(t('avatarSaved'))
      } catch (error: unknown) {
        if (isAbortError(error) || !snap.isCurrent()) return
        toast.error(formatError(error))
      } finally {
        if (snap.isCurrent()) portraitBusy.value = false
      }
    })
  }

  /** 出示加入二维码（含可复制原文）；玩家掏手机扫一下就进，不用转发链接 */
  async function invite() {
    const snap = session.capture()
    await ensureSettingsLoaded()
    if (!snap.isCurrent()) return
    inviteSeatToken.value = ''
    inviteHint.value = t('inviteNewCharacterQrHint')
    inviteTitle.value = t('inviteLink')
  }

  async function openCards() {
    await session.runExclusive('cards:load', async (snap) => {
      try {
        const r = await api<CharacterCardsResponse>(
          `/games/${encodeURIComponent(snap.gameKey)}/character-cards`,
          { signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        cards.value = r.cards || []
        showCards.value = true
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      }
    })
  }

  // Reset clears the player roster. Give the GM a direct way back to the
  // normal join flow instead of requiring them to copy an invite link first.
  function createCharacterForCurrentGame() {
    router.push({ name: 'join', query: { game: currentGame.value, share: '1' } })
  }

  async function selectCard(card: CharacterCard) {
    if (adoptLocked.value) {
      toast.error(t('adoptRequiresGmHint'))
      return
    }
    if (characterCardNeedsConversion(card, ruleMeta.value.rule_id)) {
      toast.error(t('cardRuleMismatchManage'))
      return
    }
    const targetActor = actorId.value
    await session.runExclusive(`cards:adopt:${targetActor}`, async (snap) => {
      try {
        // The server reads the card from the library by id (classic and rules-aware
        // alike); a player cannot push its own HP / gold / attributes as a "card".
        await api(`/games/${encodeURIComponent(snap.gameKey)}/character/${encodeURIComponent(targetActor)}/adopt-card`, {
          method: 'POST',
          body: JSON.stringify({ card_id: String(card.card_id || card.id || '') }),
          signal: snap.signal,
        })
        if (!snap.isCurrent()) return
        showCards.value = false
        await refreshGame()
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(apiErrorMessage(e))
      }
    })
  }

  async function allocateLevelUp(attrs: Record<string, number>) {
    const targetActor = actorId.value
    await session.runExclusive(`character:levelup:${targetActor}`, async (snap) => {
      try {
        await api(`/games/${encodeURIComponent(snap.gameKey)}/character/${encodeURIComponent(targetActor)}`, {
          method: 'PUT',
          body: JSON.stringify({ attributes: attrs }),
          signal: snap.signal,
        })
        if (!snap.isCurrent()) return
        toast.success(t('attributePointsAllocated'))
        await refreshGame()
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      }
    })
  }

  async function kick(uid: string) {
    // Pin the session before the dialog: a yes after a room switch must not
    // remove the same seat id from the room the GM just entered.
    const snap = session.capture()
    const ok = await confirm({
      title: t('kickPlayerTitle'),
      content: t('kickPlayerContent'),
      positiveText: t('kickPlayerTitle'),
      negativeText: t('cancel'),
      type: 'error',
    })
    if (!ok || !snap.isCurrent()) return
    await session.runExclusive(`seat:kick:${uid}`, async (current) => {
      try {
        await api(
          `/games/${encodeURIComponent(current.gameKey)}/character/${encodeURIComponent(uid)}`,
          { method: 'DELETE', signal: current.signal },
        )
        if (!current.isCurrent()) return
        toast.success(t('kicked'))
        await refreshGame()
      } catch (e: unknown) {
        if (isAbortError(e) || !current.isCurrent()) return
        toast.error(formatError(e))
      }
    })
  }

  async function setAway(uid: string, away: boolean) {
    await session.runExclusive(`seat:away:${uid}`, async (snap) => {
      // ai_takeover 房间里"暂离"也会把席位交给 AI：服务器可能立刻替这个角色行动。
      const handsOverToAi = away && String(detail.value?.away_control_policy || '') === 'ai_takeover'
      if (handsOverToAi) hostingUid.value = uid
      try {
        const r = await api<{ ok?: boolean; error?: string; character_name?: string }>(
          `/games/${encodeURIComponent(snap.gameKey)}/players/${encodeURIComponent(uid)}/away`,
          { method: 'POST', body: JSON.stringify({ away }), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (r.error || r.ok === false) throw new Error(r.error || t('statusSwitchFailed'))
        toast.success(t('playerAwayChanged', { name: r.character_name || uid, state: away ? t('away') : t('returned') }))
        await refreshGame()
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      } finally {
        if (snap.isCurrent()) hostingUid.value = ''
      }
    })
  }

  async function setControl(uid: string, mode: 'ai' | 'human') {
    await session.runExclusive(`seat:control:${uid}`, async (snap) => {
      // 交给 AI 时服务器会立刻接管：探索回合会先补行动再推进，权威战斗会直接
      // 走完这个席位的回合，所以请求期间先把"AI 正在接管"显示出来。
      if (mode === 'ai') hostingUid.value = uid
      try {
        const r = await api<{ ok?: boolean; error?: string }>(
          `/games/${encodeURIComponent(snap.gameKey)}/players/${encodeURIComponent(uid)}/control`,
          { method: 'POST', body: JSON.stringify({ mode }), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (r.error || r.ok === false) throw new Error(r.error || t('statusSwitchFailed'))
        toast.success(mode === 'ai' ? t('controlNowAi') : t('controlNowHuman'))
        await refreshGame()
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      } finally {
        if (snap.isCurrent()) hostingUid.value = ''
      }
    })
  }

  async function issueTakeoverToken(
    gameKey: string,
    uid: string,
    rotate: boolean,
    check = '',
    signal?: AbortSignal,
  ): Promise<string> {
    const r = await api<{ seat_token: string }>(
      `/games/${encodeURIComponent(gameKey)}/players/${encodeURIComponent(uid)}/seat-token`,
      { method: 'POST', body: JSON.stringify(check ? { rotate, check } : { rotate }), signal },
    )
    return r.seat_token
  }

  /**
   * 单个玩家的接管链接：同样走二维码弹窗。链接带的是该席位的凭证，不是公开 uid。
   * 席位还没有凭证时直接签发；已有凭证（链接在别的设备上）时，重新生成会让那台
   * 设备下线，所以必须由 GM 明确确认。
   */
  async function copyLink(uid: string) {
    const snap = session.capture()
    if (!snap.gameKey) return
    await ensureSettingsLoaded()
    if (!snap.isCurrent()) return
    const cacheKey = `${snap.gameKey}\u0000${uid}`
    // The cached link is re-validated on every open: another GM device may have
    // reissued it since. A current one comes back unchanged; a stale one is
    // treated like any seat in use and only reissued after confirmation.
    const cached = takeoverTokens.get(cacheKey) || ''
    let token = ''
    try {
      token = await issueTakeoverToken(snap.gameKey, uid, false, cached, snap.signal)
      if (!snap.isCurrent()) return
    } catch (e: unknown) {
      if (isAbortError(e) || !snap.isCurrent()) return
      if ((e as { code?: string })?.code !== 'SEAT_TOKEN_EXISTS') {
        toast.error(formatError(e))
        return
      }
      takeoverTokens.delete(cacheKey)
      if (cached) toast.warning(t('seatLinkStale'))
      const ok = await confirm({
        title: t('seatLinkReissueTitle'),
        content: t('seatLinkReissueContent'),
        positiveText: t('seatLinkReissueConfirm'),
        negativeText: t('cancel'),
        type: 'warning',
      })
      if (!ok || !snap.isCurrent()) return
      try {
        token = await issueTakeoverToken(snap.gameKey, uid, true, '', snap.signal)
        if (!snap.isCurrent()) return
      } catch (rotateError: unknown) {
        if (isAbortError(rotateError) || !snap.isCurrent()) return
        toast.error(formatError(rotateError))
        return
      }
    }
    takeoverTokens.set(cacheKey, token)
    inviteSeatToken.value = token
    inviteHint.value = t('controlLinkQrHint')
    inviteTitle.value = t('controlLink')
  }

  async function openMemberControlLink(uid: string) {
    if (!isGm.value || controlLinkBusyUid.value) return
    const snap = session.capture()
    controlLinkBusyUid.value = uid
    try {
      await copyLink(uid)
    } finally {
      if (snap.isCurrent()) controlLinkBusyUid.value = ''
    }
  }

  function onEdit(uid: string) {
    router.push({ name: 'characters', query: { edit_user: uid, game: currentGame.value } })
  }

  return {
    cards,
    showCards,
    adoptLocked,
    inviteTitle,
    inviteHint,
    inviteSeatToken,
    hostingUid,
    controlLinkBusyUid,
    showPortraitEditor,
    portraitDraft,
    portraitBusy,
    canEditOwnPortrait,
    openPortraitEditor,
    savePortrait,
    invite,
    openCards,
    createCharacterForCurrentGame,
    selectCard,
    allocateLevelUp,
    kick,
    setAway,
    setControl,
    openMemberControlLink,
    onEdit,
  }
}
