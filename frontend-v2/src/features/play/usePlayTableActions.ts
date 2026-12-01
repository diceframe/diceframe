import { onBeforeUnmount, ref, type ComputedRef, type Ref } from 'vue'
import { api, apiBlob } from '@/api/client'
import { generateCurrentRoundImage } from '@/api/generatedImages'
import { fileToBase64, resolveGameSceneImageUrl, revokeSceneImageUrl } from '@/api/sceneImages'
import type {
  BotBindTokenResponse,
  CheckResult,
  CommandResponse,
  GameDetail,
  GmStyle,
  JsonObject,
  LuckDecisionResponse,
  RuleMeta,
  StoryMode,
  WorldCandidate,
  WorldListResponse,
  WorldTemplatesResponse,
} from '@/api/types'
import { ruleSceneUrl } from '@/composables/useBackgroundImages'
import { buildRewardPolicySave } from '@/features/play/economyPrompts'
import type { PlaySessionLifecycle } from '@/features/play/usePlaySessionLifecycle'
import { isAbortError } from '@/utils/abort'
import { copyToClipboard } from '@/utils/clipboard'
import { contentLanguageOf, filterByContentLanguage } from '@/utils/contentLanguage'
import { currencyAmountToInputText, type CurrencySystem } from '@/utils/currency'

const BOT_BIND_COMMAND = '\u7ed1\u5b9a'

export interface PlayTableActionsOptions {
  session: PlaySessionLifecycle
  currentGame: Ref<string>
  detail: Ref<GameDetail | null>
  ruleMeta: Ref<RuleMeta>
  locale: Ref<string>
  economyCurrencySystem: ComputedRef<CurrencySystem | null>
  pendingCheckDecisionsCount: ComputedRef<number>
  continueAsFailure: ComputedRef<boolean>
  refreshGame: (silent?: boolean) => Promise<boolean | undefined>
  reloadPlayContext: () => Promise<void>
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
    info: (message: string) => void
    warning: (message: string) => void
  }
}

export function usePlayTableActions(options: PlayTableActionsOptions) {
  const {
    session,
    currentGame,
    detail,
    ruleMeta,
    locale,
    economyCurrencySystem,
    pendingCheckDecisionsCount,
    continueAsFailure,
    refreshGame,
    reloadPlayContext,
    t,
    formatError,
    confirm,
    toast,
  } = options

  const gmThinking = ref(false)
  const storyRecapBusy = ref(false)
  const luckBusyId = ref('')
  const showCurrentRoundImage = ref(false)
  const currentRoundImageBusy = ref(false)

  const worldCandidates = ref<WorldCandidate[]>([])
  const showWorldSwitch = ref(false)

  const showGameSettings = ref(false)
  // 房间级暂离语义：只有 GM 真正改过才提交，避免保存其它设置时把它一并覆盖掉。
  const awayPolicyInput = ref<'pause' | 'ai_takeover'>('pause')
  const awayPolicyTouched = ref(false)
  const rewardPolicyMode = ref('')
  const rewardPolicyCap = ref('')
  const rewardPolicyTouched = ref(false)

  const playSceneImageUrl = ref(ruleSceneUrl())
  const showSceneImageEditor = ref(false)
  const sceneImageDraft = ref<File | null>(null)
  const sceneImageDefaultUrl = ref(ruleSceneUrl())
  const sceneImageBusy = ref(false)
  let sceneImageSequence = 0

  session.onSessionChange(() => {
    gmThinking.value = false
    storyRecapBusy.value = false
    luckBusyId.value = ''
    showCurrentRoundImage.value = false
    currentRoundImageBusy.value = false
    showWorldSwitch.value = false
    worldCandidates.value = []
    showGameSettings.value = false
    showSceneImageEditor.value = false
    sceneImageDraft.value = null
    sceneImageBusy.value = false
  })

  async function refreshPlaySceneImage() {
    const gameKey = currentGame.value
    const fallbackRule = String(detail.value?.rule_id || ruleMeta.value.rule_id || '')
    if (!gameKey) return
    const sequence = ++sceneImageSequence
    const resolved = await resolveGameSceneImageUrl(gameKey, fallbackRule)
    if (sequence !== sceneImageSequence || gameKey !== currentGame.value) {
      revokeSceneImageUrl(resolved)
      return
    }
    const previous = playSceneImageUrl.value
    playSceneImageUrl.value = resolved
    if (previous !== resolved) revokeSceneImageUrl(previous)
  }

  async function openSceneImageEditor() {
    const snap = session.capture()
    if (!snap.gameKey) return
    sceneImageDraft.value = null
    showSceneImageEditor.value = true
    const resolved = await resolveGameSceneImageUrl(
      snap.gameKey,
      String(detail.value?.rule_id || ruleMeta.value.rule_id || ''),
      true,
    )
    if (!snap.isCurrent()) {
      revokeSceneImageUrl(resolved)
      return
    }
    const previous = sceneImageDefaultUrl.value
    sceneImageDefaultUrl.value = resolved
    if (previous !== resolved) revokeSceneImageUrl(previous)
  }

  function closeSceneImageEditor() {
    showSceneImageEditor.value = false
    sceneImageDraft.value = null
  }

  async function saveSceneImage() {
    await session.runExclusive('scene-image:save', async (snap) => {
      sceneImageBusy.value = true
      try {
        const payload: Record<string, unknown> = sceneImageDraft.value
          ? { file_data: await fileToBase64(sceneImageDraft.value), file_name: sceneImageDraft.value.name }
          : { use_default: true }
        const result = await api<{ ok?: boolean; error?: string }>(
          `/games/${encodeURIComponent(snap.gameKey)}/scene-image`,
          { method: 'POST', body: JSON.stringify(payload), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
        await refreshGame(true)
        await refreshPlaySceneImage()
        if (!snap.isCurrent()) return
        closeSceneImageEditor()
        toast.success(t('sceneImageSaved'))
      } catch (error: unknown) {
        if (isAbortError(error) || !snap.isCurrent()) return
        toast.error(formatError(error))
      } finally {
        if (snap.isCurrent()) sceneImageBusy.value = false
      }
    })
  }

  async function onLuckDecision(check: CheckResult, spend: boolean) {
    const checkId = String(check.check_id || '')
    if (!checkId || luckBusyId.value) return
    // Pin the session before opening the dialog: a confirmation that outlives
    // a room switch must not decide the luck check of the new room.
    const snap = session.capture()
    const accepted = await confirm({
      title: spend ? t('luckSpendConfirmTitle') : t('luckDeclineConfirmTitle'),
      content: spend
        ? t('luckSpendConfirm', { cost: check.luck_cost || 0 })
        : t('luckDeclineConfirm'),
      positiveText: spend ? t('spendLuckForSuccess', { cost: check.luck_cost || 0 }) : t('keepFailure'),
      type: spend ? 'warning' : 'info',
    })
    if (!accepted || !snap.isCurrent()) return
    await session.runExclusive(`luck:${checkId}`, async (current) => {
      luckBusyId.value = checkId
      const resolvingRound = pendingCheckDecisionsCount.value === 1
      if (resolvingRound) gmThinking.value = true
      try {
        const result = await api<LuckDecisionResponse>(
          `/games/${encodeURIComponent(current.gameKey)}/checks/${encodeURIComponent(checkId)}/luck`,
          { method: 'POST', body: JSON.stringify({ spend }), signal: current.signal },
        )
        if (!current.isCurrent()) return
        if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
        toast.success(t('luckDecisionSaved'))
        await refreshGame()
      } catch (error: unknown) {
        if (isAbortError(error) || !current.isCurrent()) return
        toast.error(formatError(error))
      } finally {
        if (current.isCurrent()) {
          luckBusyId.value = ''
          if (resolvingRound) gmThinking.value = false
        }
      }
    })
  }

  async function command(path: string, body: JsonObject = {}) {
    await session.runExclusive(`command:${path}`, async (snap) => {
      const thinkingCommand = path === 'advance'
      if (thinkingCommand) gmThinking.value = true
      try {
        const r = await api<CommandResponse>(
          `/games/${encodeURIComponent(snap.gameKey)}/${path}`,
          { method: 'POST', body: JSON.stringify(body), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (r.error) { toast.error(r.error); return }
        if (r.forced_waiting?.length) toast.info(t('forcedWaitingToast', { names: r.forced_waiting.join(t('listSeparator')) }))
        // 剧情正文已在时间线/对话区展示，不再用 toast 重复弹出全文
        if (path !== 'advance' && r.narration) toast.success(r.narration)
        else toast.success(t('operationDone'))
        await refreshGame()
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
        // 判定失败时后端可能已回滚到行动阶段，立即刷新让"生成中"横幅消失。
        await refreshGame()
      } finally {
        if (thinkingCommand && snap.isCurrent()) gmThinking.value = false
      }
    })
  }

  async function onForceAdvance() {
    const failure = continueAsFailure.value
    // Pin the session before the dialog: confirming after a room switch must
    // not force-advance the newly opened room.
    const snap = session.capture()
    const accepted = await confirm({
      title: t(failure ? 'gmContinueAsFailureConfirmTitle' : 'gmForceAdvanceConfirmTitle'),
      content: t(failure ? 'gmContinueAsFailureConfirm' : 'gmForceAdvanceConfirm'),
      positiveText: t(failure ? 'gmContinueAsFailure' : 'gmForceAdvance'),
      type: 'warning',
    })
    if (!accepted || !snap.isCurrent()) return
    await command('advance', { force: true })
  }

  async function generateStoryRecap() {
    if (storyRecapBusy.value) return
    await session.runExclusive('story-recap', async (snap) => {
      storyRecapBusy.value = true
      try {
        const result = await api<{ ok?: boolean; error?: string }>(
          `/games/${encodeURIComponent(snap.gameKey)}/story-recap`,
          { method: 'POST', body: '{}', signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
        toast.success(t('storyRecapGenerated'))
        await refreshGame()
      } catch (error: unknown) {
        if (isAbortError(error) || !snap.isCurrent()) return
        toast.error(formatError(error))
      } finally {
        if (snap.isCurrent()) storyRecapBusy.value = false
      }
    })
  }

  async function generateCurrentRoundImageRequest(payload: {
    prompt: string
    round: number
    panels: unknown[]
    panel_count?: number
    use_avatar_references: boolean
    combine_avatar_references: boolean
  }) {
    if (currentRoundImageBusy.value) return
    await session.runExclusive('image:current-round', async (snap) => {
      currentRoundImageBusy.value = true
      showCurrentRoundImage.value = false
      try {
        const result = await generateCurrentRoundImage(snap.gameKey, {
          prompt: payload.prompt,
          round: payload.round,
          panels: payload.panels,
          panelCount: payload.panel_count,
          useAvatarReferences: payload.use_avatar_references,
          combineAvatarReferences: payload.combine_avatar_references,
        })
        if (!snap.isCurrent()) return
        await refreshGame(true)
        if (!snap.isCurrent()) return
        toast.success(t('imageGenerated'))
        if (result.prompt_budget?.adjusted) toast.warning(t('imagePromptAdjusted'))
      } catch (error: unknown) {
        if (isAbortError(error) || !snap.isCurrent()) return
        toast.error(formatError(error))
      } finally {
        if (snap.isCurrent()) currentRoundImageBusy.value = false
      }
    })
  }

  function onCommand(text: string) { void command('gm-command', { command: text }) }
  function onPerception(uid: string, text: string) { void command('private-message', { user_id: uid, text }) }
  function onMode() { void command('mode', { solo: !detail.value?.solo_mode }) }
  function onNarrativePerspective(perspective: 'auto' | 'immersive' | 'third_person') {
    void command('settings/narrative-perspective', { perspective })
  }

  async function onStoryMode(payload: { mode: StoryMode }) {
    await session.runExclusive('settings:story-mode', async (snap) => {
      try {
        const result = await api<{ ok?: boolean; error?: string }>(
          `/games/${encodeURIComponent(snap.gameKey)}/settings/story-mode`,
          { method: 'POST', body: JSON.stringify({ mode: payload.mode }), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
        await refreshGame(true)
        if (!snap.isCurrent()) return
        toast.success(t('storyModeSaved'))
      } catch (cause: unknown) {
        if (isAbortError(cause) || !snap.isCurrent()) return
        toast.error(formatError(cause))
      }
    })
  }

  function onGmStyle(payload: { gm_style: GmStyle | null }) {
    void command('settings/gm-style', payload)
  }

  async function onAdvancementControl(payload: Record<string, string | number>) {
    await session.runExclusive('advancement:control', async (snap) => {
      try {
        const result = await api<{ ok?: boolean; error?: string }>(
          `/games/${encodeURIComponent(snap.gameKey)}/advancement/control`,
          { method: 'POST', body: JSON.stringify(payload), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (result.ok === false || result.error) throw new Error(result.error || t('operationFailed'))
        await refreshGame(true)
        if (!snap.isCurrent()) return
        toast.success(t('advancementSaved'))
      } catch (cause: unknown) {
        if (isAbortError(cause) || !snap.isCurrent()) return
        toast.error(formatError(cause))
      }
    })
  }

  async function onAccess() {
    // Pin the session before the dialog: opening/closing access after a room
    // switch must target the room the GM opened the dialog for.
    const snap = session.capture()
    const opening = detail.value?.player_access_open === false
    // Reopening a room without a password (e.g. right after an import dropped
    // it) lets anyone holding the link in: make that an explicit choice.
    if (opening && !detail.value?.has_room_password && !detail.value?.solo_mode) {
      const ok = await confirm({
        title: t('openWithoutPasswordTitle'),
        content: t('openWithoutPasswordContent'),
        positiveText: t('openWithoutPasswordConfirm'),
        negativeText: t('cancel'),
        type: 'warning',
      })
      if (!ok || !snap.isCurrent()) return
    }
    if (!snap.isCurrent()) return
    await command('player-access', { open: opening })
  }

  function openGameSettings() {
    awayPolicyInput.value = detail.value?.away_control_policy === 'ai_takeover' ? 'ai_takeover' : 'pause'
    awayPolicyTouched.value = false
    const policy = detail.value?.economy_reward_policy || {}
    rewardPolicyMode.value = policy.mode || ''
    rewardPolicyCap.value = policy.auto_reward_cap
      ? currencyAmountToInputText(policy.auto_reward_cap, economyCurrencySystem.value)
      : ''
    // 只有 GM 真正改动了奖励策略字段才提交：detail 未加载或未触碰时提交
    // 会把空 mode 当作“清除本局覆盖”，修改暂离设置就会误重置奖励策略。
    rewardPolicyTouched.value = false
    showGameSettings.value = true
  }

  async function saveGameSettings() {
    await session.runExclusive('settings:save', async (snap) => {
      try {
        // 奖励策略仅在 GM 实际改动过时提交；显式选“跟随默认”仍会清除覆盖。
        const rewardSave = buildRewardPolicySave(
          rewardPolicyTouched.value,
          rewardPolicyMode.value,
          rewardPolicyCap.value,
          economyCurrencySystem.value,
        )
        if (rewardSave) {
          const rpR = await api<{ ok?: boolean; error?: string }>(
            `/games/${encodeURIComponent(snap.gameKey)}/settings/reward-policy`,
            { method: 'POST', body: JSON.stringify(rewardSave), signal: snap.signal },
          )
          if (!snap.isCurrent()) return
          if (rpR.error || rpR.ok === false) throw new Error(rpR.error || t('settingFailed'))
          if (rewardPolicyMode.value !== '') toast.success(t('rewardPolicySaved'))
        }
        // 暂离语义仅在 GM 实际改动过时提交，理由同上。
        if (awayPolicyTouched.value) {
          const apR = await api<{ ok?: boolean; error?: string }>(
            `/games/${encodeURIComponent(snap.gameKey)}/settings/away-control-policy`,
            { method: 'POST', body: JSON.stringify({ away_control_policy: awayPolicyInput.value }), signal: snap.signal },
          )
          if (!snap.isCurrent()) return
          if (apR.error || apR.ok === false) throw new Error(apR.error || t('settingFailed'))
          toast.success(t('awayPolicySaved'))
        }
        showGameSettings.value = false
        await refreshGame()
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      }
    })
  }

  async function copyBotBind() {
    await session.runExclusive('bot-bind', async (snap) => {
      try {
        const r = await api<BotBindTokenResponse & { ok?: boolean; error?: string }>(
          `/games/${encodeURIComponent(snap.gameKey)}/bot-bind-token`,
          { method: 'POST', body: JSON.stringify({ rotate: true }), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (r?.ok === false || !r?.bind_token) throw new Error(r?.error || t('botBindFailed'))
        await copyToClipboard(`${BOT_BIND_COMMAND} ${snap.gameKey} ${r.bind_token}`)
        if (!snap.isCurrent()) return
        toast.success(t('botBindCopied'))
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      }
    })
  }

  async function openWorldSwitch() {
    await session.runExclusive('world-switch:load', async (snap) => {
      try {
        const [templateData, worldData] = await Promise.all([
          api<WorldTemplatesResponse>('/world-templates', { signal: snap.signal }),
          api<WorldListResponse>('/worlds', { signal: snap.signal }),
        ])
        if (!snap.isCurrent()) return
        const gameLanguage = contentLanguageOf({ language: detail.value?.language || locale.value })
        const templates = filterByContentLanguage(templateData.templates || [], gameLanguage)
        const loreWorlds = filterByContentLanguage(worldData.worlds || [], gameLanguage)
        const seen = new Set<string>()
        const candidates: WorldCandidate[] = []
        for (const template of templates) {
          const id = template.world_id || template.id
          if (!id) continue
          seen.add(id)
          candidates.push({
            id,
            name: template.world_name || template.name || id,
            description: template.description || '',
            source: t('templateSource'),
            default_rule: template.default_rule || '',
            entry_count: undefined,
          })
        }
        for (const w of loreWorlds) {
          const id = w.id || w.world_id
          if (!id || seen.has(id)) continue
          candidates.push({
            id,
            name: w.name || w.world_name || id,
            description: w.description || '',
            source: t('lorebookSourceShort'),
            default_rule: '',
            entry_count: w.entry_count || 0,
          })
        }
        worldCandidates.value = candidates
        showWorldSwitch.value = true
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      }
    })
  }

  async function switchWorld(worldId: string) {
    await session.runExclusive('world-switch:commit', async (snap) => {
      try {
        const r = await api<{ ok?: boolean; error?: string; world_display_name?: string }>(
          `/games/${encodeURIComponent(snap.gameKey)}/switch-world`,
          { method: 'POST', body: JSON.stringify({ world_id: worldId }), signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        if (r.error || r.ok === false) throw new Error(r.error || t('switchFailed'))
        showWorldSwitch.value = false
        toast.success(t('switchedWorld', { name: r.world_display_name || worldId }))
        await reloadPlayContext()
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      }
    })
  }

  async function lifecycle(action: string) {
    // Destructive: pin the session before the dialog so a late confirm cannot
    // reset/restart whichever room happens to be open afterwards.
    const snap = session.capture()
    const ok = await confirm({
      title: action === 'reset' ? t('resetCurrentProgress') : t('restartCurrentGame'),
      content: action === 'reset' ? t('resetCurrentContent') : t('restartCurrentContent'),
      positiveText: action === 'reset' ? t('resetProgress') : t('restartGameAction'),
      negativeText: t('cancel'),
      type: 'warning',
    })
    if (!ok || !snap.isCurrent()) return
    await command(action)
  }

  async function exportSave() {
    await session.runExclusive('save:export', async (snap) => {
      try {
        const response = await apiBlob(
          `/games/${encodeURIComponent(snap.gameKey)}/export`,
          { signal: snap.signal },
        )
        if (!snap.isCurrent()) return
        const blob = await response.blob()
        if (!snap.isCurrent()) return
        const url = URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = url
        link.download = `${detail.value?.world_name || 'save'}.json`
        link.click()
        URL.revokeObjectURL(url)
        toast.success(t('saveExported'))
      } catch (e: unknown) {
        if (isAbortError(e) || !snap.isCurrent()) return
        toast.error(formatError(e))
      }
    })
  }

  onBeforeUnmount(() => {
    sceneImageSequence += 1
    revokeSceneImageUrl(playSceneImageUrl.value)
    revokeSceneImageUrl(sceneImageDefaultUrl.value)
  })

  return {
    gmThinking,
    storyRecapBusy,
    luckBusyId,
    showCurrentRoundImage,
    currentRoundImageBusy,
    worldCandidates,
    showWorldSwitch,
    showGameSettings,
    awayPolicyInput,
    awayPolicyTouched,
    rewardPolicyMode,
    rewardPolicyCap,
    rewardPolicyTouched,
    playSceneImageUrl,
    showSceneImageEditor,
    sceneImageDraft,
    sceneImageDefaultUrl,
    sceneImageBusy,
    refreshPlaySceneImage,
    openSceneImageEditor,
    closeSceneImageEditor,
    saveSceneImage,
    onLuckDecision,
    command,
    onForceAdvance,
    generateStoryRecap,
    generateCurrentRoundImageRequest,
    onCommand,
    onPerception,
    onMode,
    onNarrativePerspective,
    onStoryMode,
    onGmStyle,
    onAdvancementControl,
    onAccess,
    openGameSettings,
    saveGameSettings,
    copyBotBind,
    openWorldSwitch,
    switchWorld,
    lifecycle,
    exportSave,
  }
}
