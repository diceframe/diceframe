export {
  CANONICAL_EMOTIONS,
  STAGE_AMBIENT_PRESETS,
  STAGE_SLOTS,
  assignStageSlots,
  getSlotNormalizedX,
  normalizeEmotion,
  type CanonicalEmotion,
  type Live2DControlPolicy,
  type Live2DModelHandle,
  type Live2DRuntimeAdapter,
  type StageActorModelKind,
  type StageActorRenderer,
  type StageActorSpec,
  type StageAmbientPreset,
  type StageSlot,
  type StageViewport,
  type VnBacklogEntry,
  type VnBeatItem,
  type VnPlaybackState,
  type VnStorySegmentInput,
} from './engine/types'

export { loadPixi } from './engine/loadPixi'
export { StageAssetPool } from './engine/StageAssetPool'
export { AmbientLightLayer } from './engine/ambientLightFilter'
export { StaticPortraitRenderer } from './engine/StaticPortraitRenderer'
export { AvatarCardRenderer } from './engine/AvatarCardRenderer'
export { Live2DActorRenderer, registerLive2DRuntime } from './engine/Live2DActorRenderer'
export { PixiStageController, type StageLayers } from './engine/PixiStageController'

export { useVnPlaybackQueue, type UseVnPlaybackQueueOptions } from './composables/useVnPlaybackQueue'
export { useVnStageState, type UseVnStageStateOptions } from './composables/useVnStageState'
export { useStageAutoAssets, type UseStageAutoAssetsOptions, type MissingPortraitNpc } from './composables/useStageAutoAssets'

export { default as VnStageView } from './components/VnStageView.vue'
export { default as VnDialogBox } from './components/VnDialogBox.vue'
export { default as VnControlBar } from './components/VnControlBar.vue'
export { default as VnBacklogDrawer } from './components/VnBacklogDrawer.vue'
export { default as StageAssetGuideBar } from './components/StageAssetGuideBar.vue'
