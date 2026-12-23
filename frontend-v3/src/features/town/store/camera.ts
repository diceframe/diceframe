import { ref, shallowRef } from 'vue'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type {
  CameraViewportNorm,
  MinimapEntityDot,
  OverlayAnchor,
} from '../types'

export interface CameraDeps {
  copy: () => TownCopy
  notify: (msg: string) => void
}

export function createCamera(deps: CameraDeps) {
  const avatarMode = ref(false)
  const followedNpcId = ref<string | null>(null)
  const inspectedNpcId = ref<string | null>(null)
  const sidePanelCollapsed = ref(true)
  const avatarSpriteUrl = ref('')
  const overlayAnchors = shallowRef<OverlayAnchor[]>([])
  const minimapDots = shallowRef<MinimapEntityDot[]>([])
  const cameraViewportNorm = shallowRef<CameraViewportNorm>({ x: 0, y: 0, w: 1, h: 1, zoom: 1 })
  const cameraCommand = ref<{
    seq: number
    kind: 'zoom_in' | 'zoom_out' | 'reset' | 'focus_npc' | 'pan_norm'
    npcId?: string
    nx?: number
    ny?: number
  } | null>(null)
  let cameraCmdSeq = 0

  function toggleAvatarMode(force?: boolean) {
    const next = typeof force === 'boolean' ? force : !avatarMode.value
    avatarMode.value = next
    if (next) {
      followedNpcId.value = null
      deps.notify(deps.copy().v2.avatarModeToastOn)
    } else {
      deps.notify(deps.copy().v2.avatarModeToastOff)
    }
    townSound.click()
  }

  function inspectNpc(npcId: string | null, follow = true) {
    inspectedNpcId.value = npcId
    if (npcId) {
      sidePanelCollapsed.value = false
    }
    if (npcId && follow) {
      followedNpcId.value = npcId
      cameraCommand.value = { seq: ++cameraCmdSeq, kind: 'focus_npc', npcId }
    } else if (!npcId) {
      followedNpcId.value = null
    }
  }

  function toggleFollowNpc(npcId: string) {
    if (followedNpcId.value === npcId) {
      followedNpcId.value = null
    } else {
      followedNpcId.value = npcId
      cameraCommand.value = { seq: ++cameraCmdSeq, kind: 'focus_npc', npcId }
    }
  }

  function requestCamera(kind: 'zoom_in' | 'zoom_out' | 'reset') {
    if (kind === 'reset') followedNpcId.value = null
    cameraCommand.value = { seq: ++cameraCmdSeq, kind }
  }

  function panCameraToNorm(nx: number, ny: number) {
    followedNpcId.value = null
    cameraCommand.value = {
      seq: ++cameraCmdSeq,
      kind: 'pan_norm',
      nx: Math.max(0, Math.min(1, nx)),
      ny: Math.max(0, Math.min(1, ny)),
    }
  }

  function updateProjectionFrame(
    anchors: OverlayAnchor[],
    dots: MinimapEntityDot[],
    viewport: CameraViewportNorm,
  ) {
    overlayAnchors.value = anchors
    minimapDots.value = dots
    cameraViewportNorm.value = viewport
  }

  return {
    avatarMode,
    followedNpcId,
    inspectedNpcId,
    sidePanelCollapsed,
    avatarSpriteUrl,
    overlayAnchors,
    minimapDots,
    cameraViewportNorm,
    cameraCommand,
    toggleAvatarMode,
    inspectNpc,
    toggleFollowNpc,
    requestCamera,
    panCameraToNorm,
    updateProjectionFrame,
  }
}
