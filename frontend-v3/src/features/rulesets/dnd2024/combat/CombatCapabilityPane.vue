<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { rulesetGameplayApi, type JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { BattleToken } from './battleView'
import { formatCombatError } from './combatSupport'
import SpellPlacementPanel from './SpellPlacementPanel.vue'
import { useCapabilityDock } from './useCapabilityDock'
import { useSpellPreview } from './useSpellPreview'
import type { GridCombat, PlaceableArea } from './useGridCombat'
import type { RulesetCombatAction, RulesetCombatActor } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  gameKey: string
  stateVersion: number
  actions: RulesetCombatAction[]
  currentActor: RulesetCombatActor | null
  tokens: BattleToken[]
  grid: GridCombat
  targetId: string
  busy?: boolean
}>()

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'preview-affected': [ids: string[]]
  'capability-placeable': [value: PlaceableArea | null]
}>()

const { t } = useAppLocale()

function numberInput(raw: string | number): number {
  if (typeof raw === 'number') return raw
  // Keep non-numeric drafts ('' / '1.') instead of coercing to 0 so controlled
  // DfInput fields do not rewrite themselves while the user is typing.
  const parsed = parseFloat(raw)
  return (Number.isNaN(parsed) ? raw : parsed) as unknown as number
}

const capabilityActions = computed(() => props.actions)
const capTargets = ref<string[]>([])
const capTargetCount = ref(1)
const aimedToken = computed(() => props.tokens.find(tok => tok.id === props.targetId) || null)
const capDock = useCapabilityDock({
  actions: capabilityActions,
  currentActor: computed(() => props.currentActor || undefined),
  stage: payload => emit('stage', payload),
  grid: props.grid,
  aimedToken,
})

const capPreview = useSpellPreview({
  gameKey: computed(() => props.gameKey),
  payload: computed(() => (
    capDock.isShapeArea.value ? capDock.capabilityPayload() : null
  )),
  version: computed(() => props.stateVersion),
  enabled: computed(() => !props.busy),
  send: (gameKey, intent) => rulesetGameplayApi.previewIntent(gameKey, intent),
  describeError: cause => formatCombatError(cause, t),
})
const capPreviewNames = computed(() => capPreview.affected.map(
  id => props.tokens.find(tok => tok.id === id)?.name || id,
))
watch(() => capPreview.affected, ids => emit('preview-affected', [...ids]), { deep: true, immediate: true })

watch(
  () => capDock.capabilityPlaceable.value,
  value => emit('capability-placeable', value),
  { immediate: true },
)

const canStageCapability = computed(() => Boolean(capDock.capabilityPayload()))
function toggleCapabilityPlacement(): void {
  if (props.grid.placingOrigin) props.grid.clearPlacement()
  else props.grid.beginPlacement()
}

watch(capabilityActions, rows => {
  if (!rows.some(r => r.capability_id === capDock.selectedCapabilityId.value)) {
    capDock.selectedCapabilityId.value = String(rows[0]?.capability_id || '')
  }
  capDock.syncCapabilityPayload()
  capDock.syncFormChoice()
}, { immediate: true })

watch(() => props.targetId, id => {
  if (id && capDock.capabilityTargets.value.some(tg => tg.actor_id === id)) {
    capDock.capabilityTargetId.value = id
  }
}, { immediate: true })

onBeforeUnmount(() => {
  emit('preview-affected', [])
  emit('capability-placeable', null)
})
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
    <DfField for-id="combat-dock-capability" :label="t('combatCapabilityLabel')" class="space-y-1">
      <DfSelect id="combat-dock-capability" v-model="capDock.selectedCapabilityId.value" size="xs" class="rounded-lg">
        <option v-for="cap in capabilityActions" :key="String(cap.capability_id)" :value="String(cap.capability_id)">
          {{ cap.label || cap.name || cap.capability_id }}
          <template v-if="cap.costs?.length"> · {{ capDock.capabilityCostLabel(cap) }}</template>
        </option>
      </DfSelect>
    </DfField>

    <DfField
      v-if="capDock.selectedCapability.value?.requires_target"
      for-id="combat-dock-capability-target"
      :label="t('rulesetSelectTarget')"
      class="space-y-1"
    >
      <DfSelect id="combat-dock-capability-target" v-model="capDock.capabilityTargetId.value" size="xs" class="rounded-lg">
        <option value="">{{ t('combatNone') }}</option>
        <option v-for="tg in capDock.capabilityTargets.value" :key="tg.actor_id" :value="tg.actor_id">
          {{ tg.name }}
        </option>
      </DfSelect>
    </DfField>

    <DfField
      v-if="capDock.selectedCapability.value?.payload && capDock.capabilityPayloadOptions().length"
      for-id="combat-dock-capability-payload"
      :label="t('combatCapabilityOptionLabel')"
      class="space-y-1"
    >
      <DfSelect
        id="combat-dock-capability-payload"
        v-model="capDock.capabilityPayloadChoice.value"
        size="xs"
        class="rounded-lg"
      >
        <option v-for="opt in capDock.capabilityPayloadOptions()" :key="String(opt)" :value="opt">
          {{ capDock.capabilityPayloadLabel(opt) }}
        </option>
      </DfSelect>
    </DfField>

    <DfField
      v-if="capDock.selectedCapability.value?.target_kind === 'position'"
      for-id="combat-dock-capability-origin"
      :label="t('combatCapabilityOriginFt')"
      class="space-y-1"
    >
      <DfInput
        id="combat-dock-capability-origin"
        type="number"
        step="5"
        class="w-28 h-8 rounded-lg font-mono text-xs"
        :model-value="capDock.capabilityOrigin.value"
        @update:model-value="capDock.capabilityOrigin.value = numberInput($event)"
      />
    </DfField>

    <SpellPlacementPanel
      v-if="capDock.isShapeArea.value"
      v-model:targets="capTargets"
      v-model:target-count="capTargetCount"
      :can-place="grid.canPlace"
      :placing="grid.placingOrigin"
      :origin="grid.originPoint"
      aim-mode
      :aim-degrees="capDock.shapeAimDegrees.value"
      :theater="!grid.isGrid"
      :needs-chosen="false"
      anchor-name=""
      :affected-names="capPreviewNames"
      :preview-pending="capPreview.loading"
      :preview-error="capPreview.error"
      :preview-active="Boolean(capDock.capabilityPayload())"
      :target-limit="1"
      :repeat-targets="false"
      :needs-targets="false"
      :legal-targets="[]"
      @toggle="toggleCapabilityPlacement"
      @clear="grid.clearPlacement()"
    />

    <DfButton
      size="xs"
      variant="primary"
      :disabled="!canStageCapability || busy"
      :loading="busy"
      @click="capDock.selectedCapability.value && capDock.stageCapability(capDock.selectedCapability.value)"
    >
      <Sparkles class="h-3.5 w-3.5" />
      <span>{{ t('rulesetExecuteAction') }}</span>
    </DfButton>
  </div>
</template>

<style scoped>
</style>
