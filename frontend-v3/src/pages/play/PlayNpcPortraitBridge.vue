<script setup lang="ts">
import { computed, defineAsyncComponent, ref, toRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ImagePlus, Settings, Sparkles, User, Wallpaper } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSegmented, { type DfSegmentedOption } from '@/components/ui/DfSegmented.vue'
import { errorMessage } from '@/api/client'
import { gamesApi, type StageAutoPortraitPolicy } from '@/api/endpoints'
import { useStageAutoAssets } from '@/features/vn-stage/composables/useStageAutoAssets'
import type {
  StandingPortraitDraftPayload,
  StandingPortraitExpressions,
  StandingPortraitRef,
} from '@/api/modules/standingPortraits'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const StandingPortraitDrawer = defineAsyncComponent(
  () => import('@/features/portraits/StandingPortraitDrawer.vue'),
)

const open = defineModel<boolean>('open', { default: false })

const props = withDefaults(defineProps<{
  gameKey: string
  players?: PlayerSeat[]
  npcs?: Array<Record<string, unknown>>
  language?: string
  sceneName?: string
  isGm?: boolean
}>(), {
  players: () => [],
  npcs: () => [],
  language: '',
  sceneName: '',
  isGm: true,
})

const emit = defineEmits<{
  saved: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const router = useRouter()

const stageAssets = useStageAutoAssets({
  gameKey: toRef(props, 'gameKey'),
  npcs: toRef(props, 'npcs'),
  currentSceneName: toRef(props, 'sceneName'),
  isGm: toRef(props, 'isGm'),
  onRefresh: () => { emit('saved') },
})

const policyOptions = computed<DfSegmentedOption[]>(() => [
  { id: 'manual', label: t('stagePolicyManual'), disabled: !props.isGm || stageAssets.busy.value },
  { id: 'auto_main', label: t('stagePolicyAutoMain'), disabled: !props.isGm || stageAssets.busy.value },
  { id: 'auto_full', label: t('stagePolicyAutoFull'), disabled: !props.isGm || stageAssets.busy.value },
])

const policyModel = computed<string>({
  get: () => stageAssets.policy.value,
  set: (next) => {
    if (!props.isGm || stageAssets.busy.value) return
    if (next === 'manual' || next === 'auto_main' || next === 'auto_full') {
      void stageAssets.setPolicy(next as StageAutoPortraitPolicy)
    }
  },
})

function openSettings() {
  open.value = false
  void router.push('/settings')
}

interface NormalizedPortraitTarget {
  kind: 'player' | 'npc'
  id: string
  name: string
  standingPortrait: StandingPortraitRef | null
  expressions: StandingPortraitExpressions | null
  voiceProfile: string
}

const activeTarget = ref<NormalizedPortraitTarget | null>(null)
const drawerOpen = ref(false)
const savingPlayer = ref(false)

function normalizePortraitRef(raw: unknown): StandingPortraitRef | null {
  if (!raw || typeof raw !== 'object') return null
  const sp = raw as StandingPortraitRef
  return sp.kind === 'upload' && sp.asset_id ? sp : null
}

function normalizeExpressions(raw: unknown): StandingPortraitExpressions | null {
  if (!raw || typeof raw !== 'object') return null
  return raw as StandingPortraitExpressions
}

const playerItems = computed<NormalizedPortraitTarget[]>(() =>
  (props.players || []).map((seat) => {
    const sheet = (seat.character_sheet || {}) as Record<string, unknown>
    return {
      kind: 'player' as const,
      id: String(seat.user_id || ''),
      name: String(seat.character_name || sheet.character_name || seat.user_id || ''),
      standingPortrait: normalizePortraitRef(sheet.standing_portrait),
      expressions: normalizeExpressions(sheet.standing_portrait_expressions),
      voiceProfile: typeof sheet.voice_profile === 'string' ? sheet.voice_profile : '',
    }
  }).filter(item => Boolean(item.id)),
)

const npcItems = computed<NormalizedPortraitTarget[]>(() =>
  (props.npcs || []).map((raw, idx) => {
    const id = String(raw.id || raw.npc_id || raw.key || raw.npc_key || raw.name || `npc-${idx}`)
    const name = String(raw.name || raw.display_name || id)
    return {
      kind: 'npc' as const,
      id,
      name,
      standingPortrait: normalizePortraitRef(raw.standing_portrait),
      expressions: normalizeExpressions(raw.standing_portrait_expressions),
      voiceProfile: typeof raw.voice_profile === 'string' ? raw.voice_profile : '',
    }
  }),
)

const hasAnyTarget = computed(() => playerItems.value.length > 0 || npcItems.value.length > 0)

function openForTarget(item: NormalizedPortraitTarget) {
  activeTarget.value = item
  drawerOpen.value = true
}

function handleDrawerClose() {
  drawerOpen.value = false
  activeTarget.value = null
}

function handleNpcSaved() {
  emit('saved')
}

async function handlePlayerDraftSaved(payload: StandingPortraitDraftPayload) {
  const target = activeTarget.value
  if (!target || target.kind !== 'player' || savingPlayer.value) return
  savingPlayer.value = true
  try {
    const res = await gamesApi.updateCharacter(props.gameKey, target.id, {
      standing_portrait: payload.standing_portrait,
      standing_portrait_expressions: Object.keys(payload.standing_portrait_expressions || {}).length
        ? payload.standing_portrait_expressions
        : null,
      voice_profile: payload.voice_profile || null,
    })
    if (res && res.ok === false) {
      toast.error(String(res.error || t('portraitSaveFailed')))
      return
    }
    toast.success(t('characterSaved'))
    emit('saved')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    savingPlayer.value = false
  }
}

watch(open, (val) => {
  if (val) {
    void stageAssets.loadState()
  } else {
    drawerOpen.value = false
    activeTarget.value = null
  }
})
</script>

<template>
  <DfModal
    :open="open && !drawerOpen"
    :title="t('playOpenPortraitStudio')"
    width="max-w-lg"
    @update:open="(val) => { if (!val) open = false }"
  >
    <div
      v-if="gameKey && stageAssets.loaded.value"
      class="mb-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3"
      data-testid="portrait-bridge-stage-assets"
    >
      <div v-if="stageAssets.imagegenAvailable.value" class="space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
            <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" aria-hidden="true" />
            <span>{{ t('stageAutoAssetTitle') }}</span>
          </span>
          <DfButton
            size="xs"
            variant="outline"
            :loading="stageAssets.busy.value"
            :disabled="!isGm || stageAssets.busy.value"
            data-testid="portrait-bridge-generate-bg-btn"
            @click="stageAssets.generateSceneBg(false)"
          >
            <Wallpaper v-if="!stageAssets.busy.value" class="h-3.5 w-3.5" aria-hidden="true" />
            <span>{{ t('stageGenerateSceneBgBtn') }}</span>
          </DfButton>
        </div>

        <DfSegmented
          v-model="policyModel"
          :options="policyOptions"
          size="sm"
          :aria-label="t('stageAutoAssetTitle')"
          data-testid="portrait-bridge-policy-selector"
        />

        <p class="text-[11.5px] leading-relaxed text-[var(--text-muted)]">
          {{ t('stagePolicyGuardrailHint') }}
        </p>
      </div>

      <div v-else class="flex flex-wrap items-center justify-between gap-2.5">
        <p class="min-w-0 flex-1 text-xs leading-relaxed text-[var(--text-secondary)]">
          {{ t('stageBridgeNoApiHint') }}
        </p>
        <DfButton
          size="xs"
          variant="outline"
          data-testid="portrait-bridge-open-settings-btn"
          @click="openSettings"
        >
          <Settings class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('stageGuideOpenSettings') }}</span>
        </DfButton>
      </div>
    </div>

    <DfEmptyState
      v-if="!hasAnyTarget"
      :icon="User"
      :title="t('storyPortraitsEmpty')"
    />
    <div v-else class="space-y-4 max-h-[60vh] overflow-y-auto pr-1">
      <section v-if="playerItems.length" class="space-y-2" data-testid="portrait-bridge-players">
        <h3 class="text-xs font-semibold text-[var(--text-secondary)]">
          {{ t('tacticalBindGroupPlayers') }}
        </h3>
        <div
          v-for="item in playerItems"
          :key="`player-${item.id}`"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2.5 flex items-center justify-between gap-3"
        >
          <div class="min-w-0 flex-1">
            <p class="text-sm font-medium text-[var(--text-primary)] truncate">{{ item.name }}</p>
            <p v-if="item.standingPortrait" class="text-[11px] text-[var(--success)]">
              {{ t('portraitStatusReady') }}
            </p>
            <p v-else class="text-[11px] text-[var(--text-muted)]">
              {{ t('portraitNoImageYet') }}
            </p>
          </div>
          <DfButton
            size="xs"
            variant="outline"
            :disabled="savingPlayer"
            :data-testid="`open-player-portrait-${item.id}`"
            @click="openForTarget(item)"
          >
            <ImagePlus class="h-3.5 w-3.5" aria-hidden="true" />
            <span>{{ t('playOpenPortraitStudio') }}</span>
          </DfButton>
        </div>
      </section>

      <section v-if="npcItems.length" class="space-y-2" data-testid="portrait-bridge-npcs">
        <h3 v-if="playerItems.length" class="text-xs font-semibold text-[var(--text-secondary)]">
          {{ t('contentGroupNpc') }}
        </h3>
        <div
          v-for="item in npcItems"
          :key="`npc-${item.id}`"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2.5 flex items-center justify-between gap-3"
        >
          <div class="min-w-0 flex-1">
            <p class="text-sm font-medium text-[var(--text-primary)] truncate">{{ item.name }}</p>
            <p v-if="item.standingPortrait" class="text-[11px] text-[var(--success)]">
              {{ t('portraitStatusReady') }}
            </p>
            <p v-else class="text-[11px] text-[var(--text-muted)]">
              {{ t('portraitNoImageYet') }}
            </p>
          </div>
          <DfButton
            size="xs"
            variant="outline"
            :data-testid="`open-npc-portrait-${item.id}`"
            @click="openForTarget(item)"
          >
            <ImagePlus class="h-3.5 w-3.5" aria-hidden="true" />
            <span>{{ t('playOpenPortraitStudio') }}</span>
          </DfButton>
        </div>
      </section>
    </div>

    <template #footer>
      <DfButton size="sm" variant="ghost" @click="open = false">{{ t('close') }}</DfButton>
    </template>
  </DfModal>

  <StandingPortraitDrawer
    v-if="drawerOpen && activeTarget"
    v-model:open="drawerOpen"
    :character-name="activeTarget.name"
    :game-key="activeTarget.kind === 'npc' ? gameKey : ''"
    :npc-id="activeTarget.kind === 'npc' ? activeTarget.id : ''"
    :language="language"
    :standing-portrait="activeTarget.standingPortrait"
    :standing-portrait-expressions="activeTarget.expressions"
    :voice-profile="activeTarget.voiceProfile"
    @saved="handleNpcSaved"
    @save-draft="handlePlayerDraftSaved"
    @close="handleDrawerClose"
  />
</template>
