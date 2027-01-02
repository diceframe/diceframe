import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { errorMessage } from '@/api/client'
import { stageAssetsApi, type StageAutoPortraitPolicy } from '@/api/endpoints'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

export interface UseStageAutoAssetsOptions {
  gameKey: Ref<string>
  npcs: Ref<Array<Record<string, unknown>>>
  currentSceneName?: Ref<string>
  hasCustomSceneBg?: Ref<boolean>
  isGm?: Ref<boolean>
  combatActive?: Ref<boolean>
  activeSpeakerId?: Ref<string>
  activeEmotion?: Ref<string>
  onRefresh?: (scope?: Array<'detail' | 'players' | 'log'>) => unknown
}

export interface MissingPortraitNpc {
  id: string
  name: string
  raw: Record<string, unknown>
}

const SKIPPED_PORTRAIT_STATUSES = new Set([
  'manual_required',
  'skipped_transient',
  'skipped_unrevealed',
  'skipped_non_humanoid_or_mob',
  'policy_disabled',
  'main_portrait_required',
])

function dismissStorageKey(gameKey: string): string {
  return `df_stage_guide_dismissed_${gameKey}`
}

function readDismissed(gameKey: string): boolean {
  if (!gameKey) return false
  try {
    return window.sessionStorage.getItem(dismissStorageKey(gameKey)) === '1'
  } catch {
    return false
  }
}

function writeDismissed(gameKey: string, value: boolean): void {
  if (!gameKey) return
  try {
    if (value) window.sessionStorage.setItem(dismissStorageKey(gameKey), '1')
    else window.sessionStorage.removeItem(dismissStorageKey(gameKey))
  } catch {
    // Ignore storage failures in restricted webviews/tests.
  }
}

function extractNpcId(raw: Record<string, unknown>): string {
  for (const field of [raw.npc_id, raw.npc_key, raw.id, raw.key, raw.speaker_id, raw.name]) {
    const clean = String(field || '').trim()
    if (clean) return clean
  }
  return ''
}

function extractNpcName(raw: Record<string, unknown>, fallbackId: string): string {
  const name = String(raw.name || raw.display_name || fallbackId).trim()
  return name || fallbackId
}

function hasStandingPortrait(raw: Record<string, unknown>): boolean {
  const sp = raw.standing_portrait
  if (!sp || typeof sp !== 'object') return false
  const assetId = (sp as Record<string, unknown>).asset_id
  return typeof assetId === 'string' && assetId.trim().length > 0
}

function hasExpressionPortrait(raw: Record<string, unknown>, emotion: string): boolean {
  const expr = raw.standing_portrait_expressions
  if (!expr || typeof expr !== 'object') return false
  const entry = (expr as Record<string, unknown>)[emotion]
  if (!entry) return false
  if (typeof entry === 'string') return entry.trim().length > 0
  if (typeof entry === 'object') {
    const assetId = (entry as Record<string, unknown>).asset_id
    return typeof assetId === 'string' && assetId.trim().length > 0
  }
  return false
}

function matchNpcRecord(
  npcs: Array<Record<string, unknown>>,
  speakerId: string,
): { id: string; raw: Record<string, unknown> } | null {
  const needle = speakerId.trim().toLowerCase()
  if (!needle) return null
  for (const raw of npcs) {
    const id = extractNpcId(raw)
    if (!id) continue
    for (const candidate of [raw.npc_id, raw.npc_key, raw.id, raw.key, raw.speaker_id, raw.name, raw.display_name]) {
      if (String(candidate || '').trim().toLowerCase() === needle) {
        return { id, raw }
      }
    }
  }
  return null
}

/**
 * Manages per-game stage asset caching policy, one-click starter pack generation,
 * session-dismissible onboarding visibility, and deduplicated auto-portrait triggers.
 */
export function useStageAutoAssets(options: UseStageAutoAssetsOptions) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  const policy = ref<StageAutoPortraitPolicy>('manual')
  const sceneBgCache = ref<Record<string, string>>({})
  const imagegenAvailable = ref(false)
  const loaded = ref(false)
  const busy = ref(false)
  const progressText = ref('')
  const autoProgressText = ref('')
  const dismissed = ref(readDismissed(options.gameKey.value))

  const attemptedAutoKeys = new Set<string>()
  const attemptedAutoSceneKeys = new Set<string>()
  let lastObservedSceneKey = ''
  let loadSeq = 0
  let inflightLoadKey = ''
  let disposed = false

  const missingPortraitNpcs = computed<MissingPortraitNpc[]>(() => {
    const seen = new Set<string>()
    const result: MissingPortraitNpc[] = []
    for (const raw of options.npcs.value || []) {
      const id = extractNpcId(raw)
      if (!id || seen.has(id) || hasStandingPortrait(raw)) continue
      seen.add(id)
      result.push({ id, name: extractNpcName(raw, id), raw })
    }
    return result
  })

  const hasCustomBg = computed(() => Boolean(options.hasCustomSceneBg?.value))

  const needsOnboarding = computed(() =>
    Boolean(!hasCustomBg.value || missingPortraitNpcs.value.length > 0),
  )

  function dismissGuide() {
    dismissed.value = true
    writeDismissed(options.gameKey.value, true)
  }

  async function loadState() {
    const key = options.gameKey.value
    if (!key) {
      loadSeq += 1
      inflightLoadKey = ''
      policy.value = 'manual'
      sceneBgCache.value = {}
      imagegenAvailable.value = false
      loaded.value = false
      return
    }
    if (inflightLoadKey === key) return
    const seq = ++loadSeq
    inflightLoadKey = key
    try {
      const res = await stageAssetsApi.getState(key)
      if (disposed || seq !== loadSeq || options.gameKey.value !== key) return
      if (res && res.ok) {
        policy.value = res.policy || 'manual'
        sceneBgCache.value = res.scene_bg_cache || {}
        imagegenAvailable.value = Boolean(res.imagegen_available)
      } else {
        policy.value = 'manual'
        sceneBgCache.value = {}
        imagegenAvailable.value = false
      }
    } catch {
      if (disposed || seq !== loadSeq || options.gameKey.value !== key) return
      policy.value = 'manual'
      sceneBgCache.value = {}
      imagegenAvailable.value = false
    } finally {
      if (inflightLoadKey === key && seq === loadSeq) inflightLoadKey = ''
      if (!disposed && seq === loadSeq && options.gameKey.value === key) {
        loaded.value = true
      }
    }
  }

  async function setPolicy(nextPolicy: StageAutoPortraitPolicy): Promise<boolean> {
    const key = options.gameKey.value
    if (!key || busy.value) return false
    try {
      const res = await stageAssetsApi.setPolicy(key, nextPolicy)
      if (!res || !res.ok) {
        toast.error(String(res?.error || t('requestFailed')))
        return false
      }
      policy.value = res.policy || nextPolicy
      toast.success(t('stagePolicyUpdatedToast'))
      return true
    } catch (err) {
      toast.error(errorMessage(err))
      return false
    }
  }

  async function generateSceneBg(force = false) {
    const key = options.gameKey.value
    if (!key || busy.value) return null
    busy.value = true
    progressText.value = t('stageProgressGeneratingSceneBg')
    try {
      const res = await stageAssetsApi.ensureSceneBg(key, {
        scene_name: options.currentSceneName?.value || '',
        force_regenerate: force,
      })
      if (!res || !res.ok) {
        toast.error(String(res?.error || t('requestFailed')))
        return null
      }
      if (res.status === 'generated') {
        if (res.scene_key) sceneBgCache.value = { ...sceneBgCache.value, [res.scene_key]: res.scene_key }
        options.onRefresh?.(['detail'])
        toast.success(t('stageSceneBgGeneratedToast'))
      } else if (res.status === 'cached') {
        options.onRefresh?.(['detail'])
        toast.info(t('stageSceneBgCachedToast'))
      } else if (res.status === 'in_progress') {
        toast.info(t('stageAssetInProgressToast'))
      }
      return res
    } catch (err) {
      toast.error(errorMessage(err))
      return null
    } finally {
      busy.value = false
      progressText.value = ''
    }
  }

  async function generateNpcPortrait(npcId: string, forceManual = true) {
    const key = options.gameKey.value
    const cleanNpcId = String(npcId || '').trim()
    if (!key || !cleanNpcId || busy.value) return null
    const matched = matchNpcRecord(options.npcs.value || [], cleanNpcId)
    const displayName = matched ? extractNpcName(matched.raw, cleanNpcId) : cleanNpcId
    busy.value = true
    progressText.value = t('stageProgressGeneratingPortrait', { name: displayName })
    try {
      const res = await stageAssetsApi.ensureNpcPortrait(key, {
        npc_id: cleanNpcId,
        emotion: '',
        force_manual: forceManual,
      })
      if (!res || !res.ok) {
        toast.error(String(res?.error || t('requestFailed')))
        return null
      }
      if (res.status === 'generated') {
        options.onRefresh?.(['detail', 'players'])
        toast.success(t('stagePortraitGeneratedToast'))
      } else if (res.status === 'cached') {
        toast.info(t('stagePortraitCachedToast'))
      } else if (res.status === 'in_progress') {
        toast.info(t('stageAssetInProgressToast'))
      } else if (res.status && SKIPPED_PORTRAIT_STATUSES.has(res.status)) {
        toast.info(t('stagePortraitSkippedToast'))
      }
      return res
    } catch (err) {
      toast.error(errorMessage(err))
      return null
    } finally {
      busy.value = false
      progressText.value = ''
    }
  }

  async function generateStarterPack() {
    const key = options.gameKey.value
    if (!key || busy.value) return
    const needBg = !hasCustomBg.value
    const targets = missingPortraitNpcs.value.slice(0, 2)
    if (!needBg && targets.length === 0) return

    busy.value = true
    let generatedAny = false
    let hadError = false
    let lastError = ''
    try {
      if (needBg) {
        progressText.value = t('stageProgressGeneratingSceneBg')
        try {
          const bgRes = await stageAssetsApi.ensureSceneBg(key, {
            scene_name: options.currentSceneName?.value || '',
            force_regenerate: false,
          })
          if (bgRes?.ok && (bgRes.status === 'generated' || bgRes.status === 'cached')) {
            generatedAny = true
          } else if (bgRes && !bgRes.ok) {
            hadError = true
            lastError = String(bgRes.error || '')
          }
        } catch (err) {
          hadError = true
          lastError = errorMessage(err)
        }
      }

      for (const npc of targets) {
        if (disposed || options.gameKey.value !== key) return
        progressText.value = t('stageProgressGeneratingPortrait', { name: npc.name })
        try {
          const res = await stageAssetsApi.ensureNpcPortrait(key, {
            npc_id: npc.id,
            emotion: '',
            force_manual: true,
          })
          if (res?.ok && (res.status === 'generated' || res.status === 'cached')) {
            generatedAny = true
          } else if (res && !res.ok) {
            hadError = true
            lastError = String(res.error || '')
          }
        } catch (err) {
          hadError = true
          lastError = errorMessage(err)
        }
      }

      if (disposed || options.gameKey.value !== key) return
      options.onRefresh?.(['detail', 'players'])
      if (generatedAny) toast.success(t('stageStarterPackDoneToast'))
      else if (hadError) toast.error(lastError || t('requestFailed'))
      else toast.info(t('stagePortraitSkippedToast'))
    } finally {
      busy.value = false
      progressText.value = ''
    }
  }

  watch(
    () => options.gameKey.value,
    (nextKey) => {
      attemptedAutoKeys.clear()
      attemptedAutoSceneKeys.clear()
      lastObservedSceneKey = ''
      dismissed.value = readDismissed(nextKey)
      void loadState()
    },
    { immediate: true },
  )

  watch(
    [
      () => options.gameKey.value,
      () => String(options.currentSceneName?.value || '').trim(),
      () => hasCustomBg.value,
      () => policy.value,
      () => imagegenAvailable.value,
      () => (options.isGm ? Boolean(options.isGm.value) : true),
      () => Boolean(options.combatActive?.value),
    ],
    ([key, cleanScene, customBgReady, currentPolicy, aiReady, gmAllowed, inCombat]) => {
      if (disposed || !key || !cleanScene) return
      const sceneKey = cleanScene.toLowerCase()
      const sceneChanged = Boolean(lastObservedSceneKey && lastObservedSceneKey !== sceneKey)
      lastObservedSceneKey = sceneKey

      if (!aiReady || !gmAllowed || inCombat) return
      if (currentPolicy !== 'auto_main' && currentPolicy !== 'auto_full') return
      // Never overwrite a user's manually uploaded scene cover on initial load;
      // auto-generate only when no custom cover exists yet or when moving to a new scene.
      if (customBgReady && !sceneChanged) return

      const attemptKey = `${key}::scene::${sceneKey}::${sceneChanged ? 'switch' : 'init'}`
      if (attemptedAutoSceneKeys.has(attemptKey)) return
      attemptedAutoSceneKeys.add(attemptKey)
      autoProgressText.value = t('stageProgressGeneratingSceneBg')
      void stageAssetsApi
        .ensureSceneBg(key, { scene_name: cleanScene, force_regenerate: false })
        .then((res) => {
          if (!disposed && res?.ok && (res.status === 'generated' || res.status === 'cached')) {
            if (res.scene_key) {
              sceneBgCache.value = { ...sceneBgCache.value, [res.scene_key]: res.scene_key }
            }
            options.onRefresh?.(['detail'])
          }
        })
        .catch(() => {
          // Keep attempt key recorded so auto-trigger never loops on transient failure.
        })
        .finally(() => {
          if (!disposed) autoProgressText.value = ''
        })
    },
  )

  watch(
    [
      () => options.gameKey.value,
      () => options.activeSpeakerId?.value || '',
      () => options.activeEmotion?.value || '',
      () => policy.value,
      () => imagegenAvailable.value,
      () => Boolean(options.combatActive?.value),
    ],
    ([key, rawSpeaker, rawEmotion, currentPolicy, aiReady, inCombat]) => {
      if (disposed || !key || !aiReady || inCombat) return
      if (currentPolicy !== 'auto_main' && currentPolicy !== 'auto_full') return
      const matched = matchNpcRecord(options.npcs.value || [], rawSpeaker)
      if (!matched) return

      const displayName = extractNpcName(matched.raw, matched.id)
      if (!hasStandingPortrait(matched.raw)) {
        const attemptKey = `${key}::${matched.id}::main`
        if (attemptedAutoKeys.has(attemptKey)) return
        attemptedAutoKeys.add(attemptKey)
        autoProgressText.value = t('stageProgressGeneratingPortrait', { name: displayName })
        void stageAssetsApi
          .ensureNpcPortrait(key, { npc_id: matched.id, emotion: '', force_manual: false })
          .then((res) => {
            if (!disposed && res?.ok && res.status === 'generated') {
              options.onRefresh?.(['detail', 'players'])
            }
          })
          .catch(() => {
            // Keep attempt key recorded so auto-trigger never loops on transient failure.
          })
          .finally(() => {
            if (!disposed) autoProgressText.value = ''
          })
        return
      }

      if (currentPolicy !== 'auto_full') return
      const cleanEmotion = String(rawEmotion || '').trim().toLowerCase()
      if (!cleanEmotion || cleanEmotion === 'neutral') return
      if (hasExpressionPortrait(matched.raw, cleanEmotion)) return

      const attemptKey = `${key}::${matched.id}::${cleanEmotion}`
      if (attemptedAutoKeys.has(attemptKey)) return
      attemptedAutoKeys.add(attemptKey)
      autoProgressText.value = t('stageProgressGeneratingPortrait', { name: displayName })
      void stageAssetsApi
        .ensureNpcPortrait(key, { npc_id: matched.id, emotion: cleanEmotion, force_manual: false })
        .then((res) => {
          if (!disposed && res?.ok && res.status === 'generated') {
            options.onRefresh?.(['detail', 'players'])
          }
        })
        .catch(() => {
          // Keep attempt key recorded so auto-trigger never loops on transient failure.
        })
        .finally(() => {
          if (!disposed) autoProgressText.value = ''
        })
    },
  )

  onBeforeUnmount(() => {
    disposed = true
  })

  return {
    policy,
    sceneBgCache,
    imagegenAvailable,
    loaded,
    busy,
    progressText,
    autoProgressText,
    dismissed,
    missingPortraitNpcs,
    hasCustomBg,
    needsOnboarding,
    loadState,
    dismissGuide,
    setPolicy,
    generateSceneBg,
    generateNpcPortrait,
    generateStarterPack,
  }
}
