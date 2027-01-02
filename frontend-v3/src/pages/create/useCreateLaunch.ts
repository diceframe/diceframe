import { onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '@/api/apiError'
import { errorMessage } from '@/api/client'
import { gamesApi } from '@/api/endpoints'
import { mapBackgroundSelection, uploadMapBackground, validateMapBackgroundFile } from '@/api/mapBackgrounds'
import { fileToBase64 } from '@/api/sceneImages'
import { buildCanonicalBookBindings, buildCreateGamePayload, clearCreateWizardDraft } from '@/features/create/createDraftStorage'
import { galCreateIsConsistent } from '@/features/create/galMode'
import { roomPasswordProblem, roomPasswordProblemMessage } from '@/features/create/roomPassword'
import { stablePayloadFingerprint } from '@/features/create/useCreationPreview'
import type { RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'
import type { CreateWizardState } from './useCreateWizardState'

export interface CreateLaunchHooks {
  buildPlayersPayload: (disc: RuleBuilderDiscovery) => Promise<Array<Record<string, unknown>> | null>
  discoverRuleBuilderCached: (ruleId: string, language: string, contextId?: string) => Promise<RuleBuilderDiscovery>
  allowLeave: () => void
}

export function useCreateLaunch(state: CreateWizardState, hooks: CreateLaunchHooks) {
  const router = useRouter()
  const { t } = useAppLocale()
  const gamesStore = useGamesStore()
  const toast = useToastStore()
  let lastBlankWorld: { sourceId: string; blankId: string } = { sourceId: '', blankId: '' }

  function blankWorldIdForAttempt(sourceWorldId: string): string {
    if (!sourceWorldId) return ''
    if (lastBlankWorld.sourceId === sourceWorldId && lastBlankWorld.blankId) {
      return lastBlankWorld.blankId
    }
    const blankId = `${sourceWorldId}_blank_${Date.now()}`
    lastBlankWorld = { sourceId: sourceWorldId, blankId }
    return blankId
  }

  function navigateBack() {
    const returnTo = String(state.route.query.return_to || '')
    const studioProject = typeof state.route.query.studio === 'string' ? state.route.query.studio.trim() : ''
    if (returnTo === 'studio' && studioProject) void router.push({ name: 'creator-studio', params: { projectId: studioProject } })
    else if (returnTo === 'library') void router.push({ name: 'library' })
    else void router.push({ name: 'overview' })
  }

  function revokeCoverPreview() {
    if (state.coverPreview.value.startsWith('blob:')) URL.revokeObjectURL(state.coverPreview.value)
    state.coverPreview.value = ''
  }

  async function handleCoverPick(file: File) {
    try {
      state.coverFileName.value = file.name
      state.coverBase64.value = await fileToBase64(file)
      revokeCoverPreview()
      state.coverPreview.value = URL.createObjectURL(file)
    } catch (err) { toast.error(errorMessage(err)) }
  }

  function handleMapBackgroundPick(file: File) {
    try { validateMapBackgroundFile(file); state.mapBackgroundFile.value = file; state.mapBackgroundFileName.value = file.name } catch { toast.error(t('mapBackgroundInvalidFile')) }
  }

  async function finishGameLaunch(gameKey: string, generatedPassword?: string) {
    clearCreateWizardDraft(); hooks.allowLeave()
    await gamesStore.load()
    toast.success(t('gameCreated'))
    if (gameKey) gamesStore.selectGame(gameKey)
    if (generatedPassword || (state.bindQqGroup.value && gameKey)) {
      state.launchSuccessModal.value = { open: true, password: generatedPassword || '', gameKey }
      return
    }
    void router.push(gameKey ? { name: 'play', query: { game: gameKey } } : '/overview')
  }

  function confirmLaunchSuccessModal() {
    const gk = state.launchSuccessModal.value.gameKey
    state.launchSuccessModal.value = { open: false, password: '', gameKey: '' }
    void router.push(gk ? { name: 'play', query: { game: gk } } : '/overview')
  }

  async function createFromSeed() {
    if (!state.seedCode.value.trim()) return
    state.creatingFromSeed.value = true
    try {
      const disc = state.selectedRuleId.value ? await hooks.discoverRuleBuilderCached(state.selectedRuleId.value, state.gameLanguage.value) : state.ruleBuilder.value
      const playersPayload = await hooks.buildPlayersPayload(disc)
      if (!playersPayload) return
      const res = await gamesApi.createFromSeed({
        seed_code: state.seedCode.value.trim(),
        solo: state.soloMode.value,
        players: playersPayload,
        language: state.gameLanguage.value,
        narrative_perspective: state.narrativePerspective.value,
        story_mode: state.storyMode.value,
      })
      if (res.ok === false || res.error) throw new Error(res.error || t('requestFailed'))
      if (res.game_key && state.coverBase64.value) {
        await gamesApi.setSceneImage(res.game_key, { file_data: state.coverBase64.value, file_name: state.coverFileName.value || 'cover.jpg' }).catch(() => null)
      }
      await finishGameLaunch(String(res.game_key || ''))
    } catch (err) { toast.error(errorMessage(err)) } finally { state.creatingFromSeed.value = false }
  }

  async function createGame() {
    if (state.launchMode.value === 'seed') { await createFromSeed(); return }
    if (!state.canAdvanceStep1.value) return
    state.creating.value = true
    try {
      const effectivePlayMode = state.isGalRule.value ? 'gal' : state.launchMode.value === 'adventure' ? 'adventure' : 'free'
      const effectiveSolo = state.isGalRule.value ? true : state.soloMode.value
      if (!galCreateIsConsistent(state.selectedRuleId.value, effectivePlayMode, effectiveSolo)) throw new Error(t('galSoloLockedHint'))
      if (state.launchMode.value === 'adventure' && !state.adventureReady.value) throw new Error(t(state.adventureIssue.value || 'adventureLaunchIncompatible'))
      if (!effectiveSolo && !state.openRoom.value) {
        const pwProblem = roomPasswordProblem(state.roomPassword.value)
        if (pwProblem) { const [key, params] = roomPasswordProblemMessage(pwProblem); throw new Error(t(key, params)) }
      }
      const disc = await hooks.discoverRuleBuilderCached(
        state.selectedRuleId.value,
        state.gameLanguage.value,
        state.creationPreview.builderContextId.value,
      )
      const playersPayload = await hooks.buildPlayersPayload(disc)
      if (!playersPayload) return
      const selectedMapBackground = state.mapBackgroundFile.value ? await uploadMapBackground(state.mapBackgroundFile.value) : mapBackgroundSelection(state.mapBackgroundChoice.value)
      const nameTrim = state.activeWorldName.value.trim() || String(state.selectedAdventure.value?.name || '')
      const descTrim = state.activeWorldDesc.value.trim()
      const hasExcludedDefaultLore = state.lorebookPolicy.value === 'world_default' && state.excludedDefaultLorebookIds.value.length > 0
      const effectiveBookIds = hasExcludedDefaultLore
        ? state.worldLorebooks.value.filter(b => !state.excludedDefaultLorebookIds.value.includes(b.id)).map(b => b.id)
        : state.selectedLorebookIds.value
      const payload = buildCreateGamePayload({
        launchMode: state.launchMode.value, effectivePlayMode, effectiveSolo, nameTrim, descTrim,
        selectedRuleId: state.selectedRuleId.value, selectedWorldId: state.activeWorldId.value, generatedWorldId: state.generatedWorldId.value,
        lorebookPolicy: state.lorebookPolicy.value, hasExcludedDefaultLore,
        bookBindings: buildCanonicalBookBindings(effectiveBookIds, state.allLorebooks.value, state.worldLorebooks.value),
        adventureBinding: state.adventureBindingPayload.value, moduleWorldApplies: state.moduleWorldApplies.value, moduleWorldId: state.moduleWorldId.value,
        adventureName: state.selectedAdventure.value?.name, adventureSummary: state.selectedAdventure.value?.summary,
        recommendedWorldInstalled: state.recommendedWorldInstalled.value, recommendedWorldId: state.recommendedWorldId.value,
        gameLanguage: state.gameLanguage.value, difficulty: state.difficulty.value, narrativePerspective: state.narrativePerspective.value, storyMode: state.storyMode.value,
        supportsAdvancement: state.supportsAdvancement.value, advancementMode: state.advancementMode.value, advancementAuthority: state.advancementAuthority.value,
        gmStyleFollowWorld: state.gmStyleFollowWorld.value, gmTone: state.gmTone.value, gmVerbosity: state.gmVerbosity.value, gmPace: state.gmPace.value, gmCustomInstructions: state.gmCustomInstructions.value,
        openRoom: state.openRoom.value, roomPassword: state.roomPassword.value, mapBackground: selectedMapBackground, players: playersPayload,
        blankWorldId: state.launchMode.value === 'template' && state.lorebookPolicy.value === 'blank'
          ? blankWorldIdForAttempt(state.activeWorldId.value)
          : undefined,
      })
      const requestBase: Record<string, unknown> = {
        ...payload,
        ...(effectiveSolo && !state.isDicelessRule.value ? { player_roll_mode: state.playerRollMode.value } : {}),
      }
      const explicitPayload = state.creationPreview.selectionPayloadForCreate(stablePayloadFingerprint(requestBase))
      const res = await gamesApi.create({
        ...requestBase,
        ...explicitPayload,
      })
      if (res.ok === false || res.error) {
        state.creationPreview.handleCreateFailure(res as Record<string, unknown>)
        throw new Error(res.error || t('requestFailed'))
      }
      state.creationPreview.resetAfterSuccess()
      lastBlankWorld = { sourceId: '', blankId: '' }
      if (res.game_key && state.coverBase64.value) {
        await gamesApi.setSceneImage(res.game_key, { file_data: state.coverBase64.value, file_name: state.coverFileName.value || 'cover.jpg' }).catch(() => null)
      }
      await finishGameLaunch(String(res.game_key || ''), res.generated_password)
    } catch (err) {
      if (err instanceof ApiError) {
        const merged: Record<string, unknown> = {
          ...(err.data || {}),
          ...(err.code ? { error_code: err.code } : {}),
          error: err.message,
        }
        const handled = state.creationPreview.handleCreateFailure(merged)
        if (!handled && (err.status === 409 || err.status === 422)) {
          state.creationPreview.rotateCreationRequestId()
        }
      }
      toast.error(errorMessage(err))
    } finally { state.creating.value = false }
  }

  function goNextStep() {
    if (state.step.value === 1 && !state.canAdvanceStep1.value) {
      toast.error(state.launchMode.value === 'adventure' && state.adventureIssue.value ? t(state.adventureIssue.value) : t('createStep1Required'))
      return
    }
    if (state.step.value === 1 && state.creationPreview.serverExplicitCreateEnabled.value && state.creationPreview.isConfirmed.value) {
      void state.creationPreview.openBuilderContext()
    }
    if (state.step.value < 3) state.step.value = (state.step.value + 1) as 1 | 2 | 3
  }

  onBeforeUnmount(() => { revokeCoverPreview() })

  return {
    navigateBack,
    revokeCoverPreview,
    handleCoverPick,
    handleMapBackgroundPick,
    finishGameLaunch,
    confirmLaunchSuccessModal,
    createFromSeed,
    createGame,
    goNextStep,
  }
}
