<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { DoorClosed, DoorOpen, Flame, Link2, Shield, Trash2, User, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import { useAppLocale } from '@/lib/i18n'
import {
  LIGHT_COLOR_PRESETS,
  WALL_BLOCKS_RESTRICTION,
  dispositionToInt,
  nextDoorToggleState,
} from './tacticalDocument'

export type SelectedPlaceableKind = 'token' | 'wall' | 'light'

const props = withDefaults(defineProps<{
  kind: SelectedPlaceableKind
  item: Record<string, unknown>
  gameKey?: string
  readonly?: boolean
}>(), {
  gameKey: '',
  readonly: false,
})

const emit = defineEmits<{
  close: []
  'update-token': [tokenId: string, patch: Record<string, unknown>]
  'delete-token': [tokenId: string]
  'bind-token': [token: Record<string, unknown>]
  'update-wall': [wallId: string, patch: Record<string, unknown>]
  'delete-wall': [wallId: string]
  'update-light': [lightId: string, patch: Record<string, unknown>]
  'delete-light': [lightId: string]
}>()

const { t } = useAppLocale()

const itemId = computed(() => String(props.item.canonical_id || ''))

function toNumber(value: string | number): number {
  if (typeof value === 'number') return Number.isFinite(value) ? value : 0
  // Keep non-numeric drafts ('' / '1.') as-is: DfInput is controlled, so coercing
  // them to 0 would rewrite the field and make decimal values untypable.
  const parsed = parseFloat(value)
  return (Number.isNaN(parsed) ? value : parsed) as unknown as number
}

// Token drafts
const tokName = ref('')
const tokWidth = ref(1)
const tokHeight = ref(1)
const tokDisp = ref(0)
const tokRot = ref(0)
const tokAlpha = ref(1)
const tokLocked = ref(false)
const tokHidden = ref(false)
const portraitUrl = ref('')

// Wall / Door drafts
const wallDirection = ref(0)
const wallDoor = ref(0)
const wallDoorState = ref(0)
const wallBlocksMove = ref(true)
const wallBlocksSight = ref(true)

// Light drafts
const lightDim = ref(30)
const lightBright = ref(15)
const lightIntensity = ref(0.7)
const lightAngle = ref(360)
const lightColor = ref('#ffd27f')
const lightHidden = ref(false)

const tokenActorSummary = computed(() => {
  const refObj = props.item.actor_ref as Record<string, unknown> | null | undefined
  if (!refObj || typeof refObj !== 'object') return ''
  return `${String(refObj.kind || 'actor')}:${String(refObj.id || '')}`
})

let portraitSeq = 0

async function syncPortrait() {
  const seq = ++portraitSeq
  if (props.kind !== 'token') {
    portraitUrl.value = ''
    return
  }
  const tex = props.item.texture as Record<string, unknown> | null | undefined
  if (!tex || typeof tex !== 'object') {
    portraitUrl.value = ''
    return
  }
  const assetId = String(tex.asset_id || '')
  const sourcePath = String(tex.source_path || '')
  if (assetId && props.gameKey) {
    const key = props.gameKey
    try {
      const url = await resolveAuthBlobUrl(
        `/games/${encodeURIComponent(key)}/generated-images/${encodeURIComponent(assetId)}`,
      )
      if (seq !== portraitSeq) return
      portraitUrl.value = url
      return
    } catch { /* fallback to source_path */ }
  }
  if (seq !== portraitSeq) return
  portraitUrl.value = sourcePath.startsWith('http') || sourcePath.startsWith('/') ? sourcePath : ''
}

watch(
  () => [props.kind, props.item] as const,
  ([k, raw]) => {
    if (k === 'token') {
      const disp = (raw.display as Record<string, unknown> | undefined)?.name
      const ext = (raw.extensions as Record<string, unknown> | undefined)?.name
      tokName.value = String(disp || ext || raw.name || raw.canonical_id || '')
      const sz = (raw.size as Record<string, unknown> | undefined) || {}
      tokWidth.value = Number(sz.width ?? 1)
      tokHeight.value = Number(sz.height ?? 1)
      tokDisp.value = dispositionToInt(raw.disposition as number | string | undefined)
      tokRot.value = Number(raw.rotation ?? 0)
      tokAlpha.value = raw.alpha !== undefined ? Number(raw.alpha) : 1
      tokLocked.value = Boolean(raw.locked)
      tokHidden.value = Boolean(raw.hidden)
      void syncPortrait()
    } else if (k === 'wall') {
      wallDirection.value = Number(raw.direction ?? 0)
      wallDoor.value = Number(raw.door ?? 0)
      wallDoorState.value = Number(raw.door_state ?? raw.ds ?? 0)
      const restr = (raw.restrictions as Record<string, number> | undefined) || {}
      wallBlocksMove.value = Number(restr.move ?? WALL_BLOCKS_RESTRICTION) > 0
      wallBlocksSight.value = Number(restr.sight ?? WALL_BLOCKS_RESTRICTION) > 0
    } else if (k === 'light') {
      const rad = raw.radius
      lightDim.value = typeof rad === 'object' && rad ? Number((rad as Record<string, number>).dim ?? 30) : Number(rad ?? 30)
      lightBright.value = typeof rad === 'object' && rad ? Number((rad as Record<string, number>).bright ?? 15) : Math.round(lightDim.value * 0.5)
      lightIntensity.value = Number(raw.intensity ?? 0.7)
      lightAngle.value = Number(raw.angle ?? 360)
      lightColor.value = String(raw.color || '#ffd27f')
      lightHidden.value = Boolean(raw.hidden)
    }
  },
  { immediate: true, deep: true },
)

function saveToken() {
  emit('update-token', itemId.value, {
    name: tokName.value.trim(),
    size: { width: Math.max(0.25, tokWidth.value), height: Math.max(0.25, tokHeight.value) },
    disposition: tokDisp.value,
    rotation: tokRot.value,
    alpha: tokAlpha.value,
    locked: tokLocked.value,
    hidden: tokHidden.value,
  })
}

function saveWall() {
  emit('update-wall', itemId.value, {
    direction: wallDirection.value,
    door: wallDoor.value,
    door_state: wallDoor.value > 0 ? wallDoorState.value : 0,
    restrictions: {
      move: wallBlocksMove.value ? WALL_BLOCKS_RESTRICTION : 0,
      sight: wallBlocksSight.value ? WALL_BLOCKS_RESTRICTION : 0,
      sound: 0,
      light: 0,
    },
  })
}

function toggleDoorQuick() {
  const next = nextDoorToggleState(wallDoorState.value)
  wallDoorState.value = next
  emit('update-wall', itemId.value, { door: Math.max(1, wallDoor.value), door_state: next })
}

function saveLight() {
  emit('update-light', itemId.value, {
    radius: { dim: Math.max(0, lightDim.value), bright: Math.max(0, lightBright.value) },
    intensity: Math.max(0, Math.min(1, lightIntensity.value)),
    angle: Math.max(0, Math.min(360, lightAngle.value)),
    color: /^#[0-9a-fA-F]{6}$/u.test(lightColor.value) ? lightColor.value : '#ffd27f',
    hidden: lightHidden.value,
  })
}
</script>

<template>
  <div class="df-on-media absolute inset-x-2 bottom-2 top-auto z-20 w-auto max-h-[55dvh] overflow-y-auto md:inset-x-auto md:bottom-auto md:top-3 md:right-3.5 md:w-72 md:max-h-[80%] rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface-1)]/95 p-3.5 shadow-2xl space-y-3 text-xs text-[var(--text-primary)]">
    <div class="flex items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]">
      <div class="flex items-center gap-1.5 min-w-0">
        <User v-if="kind === 'token'" class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
        <Shield v-else-if="kind === 'wall'" class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
        <Flame v-else class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
        <strong class="text-[var(--accent-strong)] truncate">
          {{ kind === 'token' ? (tokName || itemId) : kind === 'wall' ? (wallDoor > 0 ? t('tacticalDoorInspector') : t('tacticalWallInspector')) : t('tacticalLightInspector') }}
        </strong>
      </div>
      <DfButton size="icon" variant="ghost" class="h-9 w-9 sm:h-7 sm:w-7 shrink-0" :title="t('close')" :aria-label="t('close')" @click="emit('close')">
        <X class="h-4 w-4" />
      </DfButton>
    </div>

    <!-- TOKEN INSPECTOR (Portrait, Size, Faction, Actor Binding, Transform) -->
    <template v-if="kind === 'token'">
      <div class="flex items-center gap-2.5">
        <div class="h-12 w-12 rounded-xl overflow-hidden border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center shrink-0">
          <img v-if="portraitUrl" :src="portraitUrl" :alt="tokName" class="h-full w-full object-cover" />
          <span v-else class="text-sm font-bold text-[var(--accent-strong)]">{{ (tokName || 'TK').slice(0, 2).toUpperCase() }}</span>
        </div>
        <div class="min-w-0 flex-1 space-y-1">
          <DfInput v-model="tokName" :aria-label="t('name')" class="h-7 rounded-lg bg-[var(--bg-surface-2)] px-2 text-xs" />
          <div class="flex items-center justify-between gap-1 text-[10.5px] text-[var(--text-muted)]">
            <span class="truncate">{{ tokenActorSummary || t('tacticalActorUnbound') }}</span>
            <button v-if="!readonly" type="button" class="inline-flex items-center gap-0.5 text-[var(--accent-strong)] hover:underline cursor-pointer shrink-0" @click="emit('bind-token', item)">
              <Link2 class="h-3 w-3" />{{ t('tacticalActorBind') }}
            </button>
          </div>
        </div>
      </div>

      <div class="grid grid-cols-3 gap-2">
        <DfField for-id="tactical-token-width" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tacticalTokenWidth') }}</label>
            <DfInput :id="id" type="number" step="0.5" min="0.5" :model-value="tokWidth" class="h-7 rounded bg-[var(--bg-surface-2)] px-2 font-mono text-xs" @update:model-value="tokWidth = toNumber($event)" />
          </template>
        </DfField>
        <DfField for-id="tactical-token-height" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tacticalTokenHeight') }}</label>
            <DfInput :id="id" type="number" step="0.5" min="0.5" :model-value="tokHeight" class="h-7 rounded bg-[var(--bg-surface-2)] px-2 font-mono text-xs" @update:model-value="tokHeight = toNumber($event)" />
          </template>
        </DfField>
        <DfField for-id="tactical-token-disposition" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tokenDisposition') }}</label>
            <DfSelect :id="id" size="xs" class="h-7 rounded bg-[var(--bg-surface-2)] pl-1.5 pr-7 text-[11px]" :model-value="tokDisp" @update:model-value="tokDisp = toNumber($event)">
              <option :value="1">{{ t('friendly') }}</option>
              <option :value="0">{{ t('neutral') }}</option>
              <option :value="-1">{{ t('hostile') }}</option>
              <option :value="-2">{{ t('tacticalDispositionSecret') }}</option>
            </DfSelect>
          </template>
        </DfField>
      </div>

      <DfField for-id="tactical-token-rotation" class="space-y-1">
        <template #default="{ id }">
          <label :for="id" class="flex justify-between text-[11px] text-[var(--text-muted)]"><span>{{ t('tacticalRotation') }}</span><span>{{ tokRot }}°</span></label>
          <DfInput :id="id" type="range" min="0" max="360" step="15" :model-value="tokRot" class="h-auto w-full border-0 bg-transparent p-0 accent-[var(--accent)]" @update:model-value="tokRot = toNumber($event)" />
        </template>
      </DfField>
      <DfField for-id="tactical-token-opacity" class="space-y-1">
        <template #default="{ id }">
          <label :for="id" class="flex justify-between text-[11px] text-[var(--text-muted)]"><span>{{ t('tacticalOpacity') }}</span><span>{{ Math.round(tokAlpha * 100) }}%</span></label>
          <DfInput :id="id" type="range" min="0.2" max="1" step="0.1" :model-value="tokAlpha" class="h-auto w-full border-0 bg-transparent p-0 accent-[var(--accent)]" @update:model-value="tokAlpha = toNumber($event)" />
        </template>
      </DfField>
      <div class="flex items-center gap-3">
        <label class="inline-flex items-center gap-1.5"><DfSwitch :model-value="tokLocked" :label="t('tacticalLocked')" @update:model-value="tokLocked = $event" /><span>{{ t('tacticalLocked') }}</span></label>
        <label class="inline-flex items-center gap-1.5"><DfSwitch :model-value="tokHidden" :label="t('tacticalHidden')" @update:model-value="tokHidden = $event" /><span>{{ t('tacticalHidden') }}</span></label>
      </div>
      <div v-if="!readonly" class="flex gap-1.5 pt-1">
        <DfButton size="xs" variant="primary" class="flex-1" @click="saveToken">{{ t('saveAction') }}</DfButton>
        <DfButton size="xs" variant="danger" :title="`${t('delete')} ${itemId}`" :aria-label="`${t('delete')} ${itemId}`" @click="emit('delete-token', itemId)"><Trash2 class="h-3.5 w-3.5" /></DfButton>
      </div>
    </template>

    <!-- WALL / DOOR INSPECTOR -->
    <template v-else-if="kind === 'wall'">
      <div class="grid grid-cols-2 gap-2">
        <DfField for-id="tactical-wall-direction" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tacticalWallDirection') }}</label>
            <DfSelect :id="id" size="xs" class="h-7 rounded bg-[var(--bg-surface-2)] pl-1.5 pr-7 text-[11px]" :model-value="wallDirection" @update:model-value="wallDirection = toNumber($event)">
              <option :value="0">{{ t('tacticalDirectionBoth') }}</option>
              <option :value="1">{{ t('tacticalDirectionLeft') }}</option>
              <option :value="2">{{ t('tacticalDirectionRight') }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField for-id="tactical-door-kind" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tacticalDoorKind') }}</label>
            <DfSelect :id="id" size="xs" class="h-7 rounded bg-[var(--bg-surface-2)] pl-1.5 pr-7 text-[11px]" :model-value="wallDoor" @update:model-value="wallDoor = toNumber($event)">
              <option :value="0">{{ t('tacticalDoorNone') }}</option>
              <option :value="1">{{ t('tacticalDoorNormal') }}</option>
              <option :value="2">{{ t('tacticalDoorSecret') }}</option>
            </DfSelect>
          </template>
        </DfField>
      </div>

      <div v-if="wallDoor > 0" class="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium">{{ t('tacticalDoorState') }}</span>
          <DfButton v-if="!readonly" size="xs" variant="outline" @click="toggleDoorQuick">
            <DoorOpen v-if="wallDoorState !== 1" class="h-3.5 w-3.5" />
            <DoorClosed v-else class="h-3.5 w-3.5" />
            <span>{{ wallDoorState === 1 ? t('tacticalDoorCloseAction') : t('tacticalDoorOpenAction') }}</span>
          </DfButton>
        </div>
        <DfField for-id="tactical-door-state" class="space-y-0">
          <template #default="{ id }">
            <label :for="id" class="sr-only">{{ t('tacticalDoorState') }}</label>
            <DfSelect :id="id" size="xs" class="h-7 rounded bg-[var(--bg-surface-1)] pl-2 pr-7 text-[11px]" :model-value="wallDoorState" @update:model-value="wallDoorState = toNumber($event)">
              <option :value="0">{{ t('tacticalDoorClosed') }}</option>
              <option :value="1">{{ t('tacticalDoorOpen') }}</option>
              <option :value="2">{{ t('tacticalDoorLocked') }}</option>
            </DfSelect>
          </template>
        </DfField>
      </div>

      <div class="flex flex-col gap-1.5">
        <label class="inline-flex items-center gap-1.5"><DfSwitch :model-value="wallBlocksMove" :label="t('tacticalWallBlocksMove')" @update:model-value="wallBlocksMove = $event" /><span>{{ t('tacticalWallBlocksMove') }}</span></label>
        <label class="inline-flex items-center gap-1.5"><DfSwitch :model-value="wallBlocksSight" :label="t('tacticalWallBlocksSight')" @update:model-value="wallBlocksSight = $event" /><span>{{ t('tacticalWallBlocksSight') }}</span></label>
      </div>

      <div v-if="!readonly" class="flex gap-1.5 pt-1">
        <DfButton size="xs" variant="primary" class="flex-1" @click="saveWall">{{ t('saveAction') }}</DfButton>
        <DfButton size="xs" variant="danger" :title="`${t('delete')} ${itemId}`" :aria-label="`${t('delete')} ${itemId}`" @click="emit('delete-wall', itemId)"><Trash2 class="h-3.5 w-3.5" /></DfButton>
      </div>
    </template>

    <!-- LIGHT INSPECTOR -->
    <template v-else>
      <div class="grid grid-cols-2 gap-2">
        <DfField for-id="tactical-light-dim" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tacticalLightDim') }}</label>
            <DfInput :id="id" type="number" min="0" step="5" :model-value="lightDim" class="h-7 rounded bg-[var(--bg-surface-2)] px-2 font-mono text-xs" @update:model-value="lightDim = toNumber($event)" />
          </template>
        </DfField>
        <DfField for-id="tactical-light-bright" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tacticalLightBright') }}</label>
            <DfInput :id="id" type="number" min="0" step="5" :model-value="lightBright" class="h-7 rounded bg-[var(--bg-surface-2)] px-2 font-mono text-xs" @update:model-value="lightBright = toNumber($event)" />
          </template>
        </DfField>
        <DfField for-id="tactical-light-intensity" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tacticalLightIntensity') }}</label>
            <DfInput :id="id" type="number" min="0" max="1" step="0.1" :model-value="lightIntensity" class="h-7 rounded bg-[var(--bg-surface-2)] px-2 font-mono text-xs" @update:model-value="lightIntensity = toNumber($event)" />
          </template>
        </DfField>
        <DfField for-id="tactical-light-angle" class="space-y-0.5">
          <template #default="{ id }">
            <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('tacticalLightAngle') }}</label>
            <DfInput :id="id" type="number" min="0" max="360" step="15" :model-value="lightAngle" class="h-7 rounded bg-[var(--bg-surface-2)] px-2 font-mono text-xs" @update:model-value="lightAngle = toNumber($event)" />
          </template>
        </DfField>
      </div>

      <div class="space-y-1.5">
        <div class="flex items-center gap-2">
          <DfInput type="color" :aria-label="t('tacticalLightColor')" :model-value="lightColor" class="h-7 w-9 rounded border border-[var(--border-subtle)] bg-transparent p-0 cursor-pointer" @update:model-value="lightColor = String($event)" />
          <DfInput :aria-label="t('tacticalLightColor')" :model-value="lightColor" class="h-7 flex-1 w-auto rounded bg-[var(--bg-surface-2)] px-2 font-mono text-[11px]" @update:model-value="lightColor = String($event)" />
        </div>
        <div class="flex flex-wrap gap-1">
          <button
            v-for="p in LIGHT_COLOR_PRESETS"
            :key="p.key"
            type="button"
            class="h-6 w-6 rounded-full border-2 cursor-pointer"
            :style="{ backgroundColor: p.color }"
            :class="lightColor.toLowerCase() === p.color ? 'border-white scale-110' : 'border-transparent opacity-80'"
            @click="lightColor = p.color"
          />
        </div>
      </div>

      <label class="inline-flex items-center gap-1.5"><DfSwitch :model-value="lightHidden" :label="t('tacticalHidden')" @update:model-value="lightHidden = $event" /><span>{{ t('tacticalHidden') }}</span></label>

      <div v-if="!readonly" class="flex gap-1.5 pt-1">
        <DfButton size="xs" variant="primary" class="flex-1" @click="saveLight">{{ t('saveAction') }}</DfButton>
        <DfButton size="xs" variant="danger" :title="`${t('delete')} ${itemId}`" :aria-label="`${t('delete')} ${itemId}`" @click="emit('delete-light', itemId)"><Trash2 class="h-3.5 w-3.5" /></DfButton>
      </div>
    </template>
  </div>
</template>
