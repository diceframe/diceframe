<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type {
  RulesetGmOverrideActor,
  RulesetSceneFacts,
} from './gmFieldContract'

type FactKind = 'ambient_light' | 'light_sources' | 'discovery_dc' | 'special_senses' | 'object_effects' | 'area_effects'

const props = withDefaults(defineProps<{
  sceneFacts?: RulesetSceneFacts | null
  actors?: RulesetGmOverrideActor[]
  busy?: boolean
}>(), {
  sceneFacts: null,
  actors: () => [],
  busy: false,
})

const emit = defineEmits<{ submit: [payload: JsonRecord] }>()
const { t } = useAppLocale()

const kind = ref<FactKind>('ambient_light')
const visibility = ref<'public' | 'gm'>('public')
const ambientLevel = ref('dim')
const lightId = ref('')
const lightLabel = ref('')
const lightRadius = ref<number | string>(20)
const lightLevel = ref('bright')
const discoveryDc = ref<number | string>(15)
const discoveryReason = ref('')
const senseActor = ref('')
const senseCode = ref('')
const senseRange = ref<number | string>(30)
const senseLabel = ref('')
const effectId = ref('')
const effectLabel = ref('')
const effectCode = ref('')
const effectRadius = ref<number | string>(10)
const clearKind = ref<FactKind>('ambient_light')
const clearFactId = ref('')
const clearReason = ref('')

const facts = computed(() => props.sceneFacts?.facts || {})
const lightRows = computed(() => Object.values(facts.value.light_sources || {}))
const senseRows = computed(() => Object.values(facts.value.special_senses || {}))
const objectRows = computed(() => Object.values(facts.value.object_effects || {}))
const areaRows = computed(() => Object.values(facts.value.area_effects || {}))
const sceneTitle = computed(() => {
  const label = props.sceneFacts?.label || ''
  const id = props.sceneFacts?.scene_id || ''
  if (label && id) return `${label} (${id})`
  return label || id
})
const hasFacts = computed(() => Boolean(
  facts.value.ambient_light
  || facts.value.discovery_dc
  || lightRows.value.length
  || senseRows.value.length
  || objectRows.value.length
  || areaRows.value.length
))

const kindOptions = computed(() => [
  { value: 'ambient_light', label: t('fieldGmFactKindAmbientLight') },
  { value: 'light_sources', label: t('fieldGmFactKindLightSources') },
  { value: 'discovery_dc', label: t('fieldGmFactKindDiscoveryDc') },
  { value: 'special_senses', label: t('fieldGmFactKindSpecialSenses') },
  { value: 'object_effects', label: t('fieldGmFactKindObjectEffects') },
  { value: 'area_effects', label: t('fieldGmFactKindAreaEffects') },
])
const visibilityOptions = computed(() => [
  { value: 'public', label: t('fieldGmFactPublic') },
  { value: 'gm', label: t('fieldGmFactGm') },
])
const ambientOptions = computed(() => [
  { value: 'bright', label: t('fieldGmFactBright') },
  { value: 'dim', label: t('fieldGmFactDim') },
  { value: 'dark', label: t('fieldGmFactDark') },
])
const lightOptions = computed(() => [
  { value: 'bright', label: t('fieldGmFactBright') },
  { value: 'dim', label: t('fieldGmFactDim') },
])
const actorOptions = computed(() => props.actors.map(row => ({
  value: row.actor_id,
  label: row.name || row.actor_id,
})))

function intValue(value: number | string | null | undefined): number | null {
  if (value === null || value === undefined) return null
  if (typeof value === 'string' && value.trim() === '') return null
  const parsed = Number(value)
  return Number.isInteger(parsed) ? parsed : null
}

function sceneId(): string {
  const id = String(props.sceneFacts?.scene_id || '').trim()
  return id
}

function levelLabel(value: string | undefined): string {
  if (value === 'bright') return t('fieldGmFactBright')
  if (value === 'dim') return t('fieldGmFactDim')
  if (value === 'dark') return t('fieldGmFactDark')
  return value || ''
}

function visibilityLabel(value: string | undefined): string {
  return value === 'gm' ? t('fieldGmFactGm') : t('fieldGmFactPublic')
}

const canSet = computed(() => {
  if (props.busy) return false
  if (kind.value === 'ambient_light') return Boolean(ambientLevel.value)
  if (kind.value === 'light_sources') {
    return Boolean(lightId.value.trim()) && intValue(lightRadius.value) !== null
  }
  if (kind.value === 'discovery_dc') {
    return intValue(discoveryDc.value) !== null && Boolean(discoveryReason.value.trim())
  }
  if (kind.value === 'object_effects' || kind.value === 'area_effects') {
    if (!effectId.value.trim() || !effectLabel.value.trim() || !effectCode.value.trim()) return false
    return kind.value === 'object_effects' || intValue(effectRadius.value) !== null
  }
  return Boolean(senseActor.value)
    && Boolean(senseCode.value.trim())
    && intValue(senseRange.value) !== null
})

function submitSet(): void {
  if (!canSet.value) return
  let fact: JsonRecord
  if (kind.value === 'ambient_light') {
    fact = { kind: 'ambient_light', level: ambientLevel.value, visibility: visibility.value }
  } else if (kind.value === 'light_sources') {
    fact = {
      kind: 'light_sources',
      id: lightId.value.trim(),
      radius_ft: intValue(lightRadius.value),
      level: lightLevel.value,
      visibility: visibility.value,
      ...(lightLabel.value.trim() ? { label: lightLabel.value.trim() } : {}),
    }
  } else if (kind.value === 'discovery_dc') {
    fact = {
      kind: 'discovery_dc',
      dc: intValue(discoveryDc.value),
      reason: discoveryReason.value.trim(),
      visibility: visibility.value,
    }
  } else if (kind.value === 'object_effects' || kind.value === 'area_effects') {
    fact = {
      kind: kind.value,
      id: effectId.value.trim(),
      label: effectLabel.value.trim(),
      effect: effectCode.value.trim(),
      visibility: visibility.value,
      ...(kind.value === 'area_effects' ? { radius_ft: intValue(effectRadius.value) } : {}),
    }
  } else {
    fact = {
      kind: 'special_senses',
      actor_id: senseActor.value,
      code: senseCode.value.trim(),
      range_ft: intValue(senseRange.value),
      visibility: visibility.value,
      ...(senseLabel.value.trim() ? { label: senseLabel.value.trim() } : {}),
    }
  }
  const scene_id = sceneId()
  emit('submit', {
    type: 'scene.fact.set',
    ...(scene_id ? { scene_id } : {}),
    fact,
  })
}

function submitClear(): void {
  if (props.busy) return
  const scene_id = sceneId()
  emit('submit', {
    type: 'scene.fact.clear',
    ...(scene_id ? { scene_id } : {}),
    fact_kind: clearKind.value,
    ...(clearFactId.value.trim() ? { fact_id: clearFactId.value.trim() } : {}),
    ...(clearReason.value.trim() ? { reason: clearReason.value.trim() } : {}),
  })
}

watch(() => props.actors, rows => {
  if (!senseActor.value && rows.length) senseActor.value = rows[0]!.actor_id
  if (!rows.some(row => row.actor_id === senseActor.value)) {
    senseActor.value = rows[0]?.actor_id || ''
  }
}, { immediate: true })
</script>

<template>
  <section
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3"
    data-testid="field-gm-facts"
  >
    <div class="space-y-0.5">
      <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ t('fieldGmFactsTitle') }}</h3>
      <p class="text-xs text-[var(--text-muted)]">{{ t('fieldGmFactsHint') }}</p>
    </div>

    <div class="text-xs text-[var(--text-secondary)]">
      <span class="font-medium">{{ t('fieldGmFactsScene') }}:</span>
      <span class="ml-1">{{ sceneTitle || '—' }}</span>
    </div>

    <p
      v-if="!hasFacts"
      class="text-xs text-[var(--text-muted)]"
      data-testid="field-gm-facts-empty"
    >
      {{ t('fieldGmFactsEmpty') }}
    </p>
    <ul v-else class="space-y-1 text-xs text-[var(--text-secondary)]" data-testid="field-gm-facts-list">
      <li v-if="facts.ambient_light" data-testid="field-gm-fact-ambient">
        {{ t('fieldGmFactKindAmbientLight') }}: {{ levelLabel(facts.ambient_light.level) }} · {{ visibilityLabel(facts.ambient_light.visibility) }}
      </li>
      <li
        v-for="row in lightRows"
        :key="`light-${row.id}`"
        data-testid="field-gm-fact-light"
      >
        {{ t('fieldGmFactKindLightSources') }}: {{ row.label || row.id }} · {{ levelLabel(row.level) }} · {{ t('fieldGmFactRadius') }} {{ row.radius_ft }} · {{ visibilityLabel(row.visibility) }}
      </li>
      <li v-if="facts.discovery_dc" data-testid="field-gm-fact-dc">
        {{ t('fieldGmFactKindDiscoveryDc') }}: {{ t('fieldGmFactDc') }} {{ facts.discovery_dc.dc }} · {{ facts.discovery_dc.reason }} · {{ visibilityLabel(facts.discovery_dc.visibility) }}
      </li>
      <li
        v-for="row in senseRows"
        :key="`sense-${row.actor_id}-${row.code}`"
        data-testid="field-gm-fact-sense"
      >
        {{ t('fieldGmFactKindSpecialSenses') }}: {{ row.actor_id }} · {{ row.code }} · {{ t('fieldGmFactRange') }} {{ row.range_ft }} · {{ visibilityLabel(row.visibility) }}
      </li>
      <li
        v-for="row in objectRows"
        :key="`object-${row.id}`"
        data-testid="field-gm-fact-object"
      >
        {{ t('fieldGmFactKindObjectEffects') }}: {{ row.label || row.id }} · {{ row.effect }} · {{ visibilityLabel(row.visibility) }}
      </li>
      <li
        v-for="row in areaRows"
        :key="`area-${row.id}`"
        data-testid="field-gm-fact-area"
      >
        {{ t('fieldGmFactKindAreaEffects') }}: {{ row.label || row.id }} · {{ row.effect }} · {{ t('fieldGmFactRadius') }} {{ row.radius_ft }} · {{ visibilityLabel(row.visibility) }}
      </li>
    </ul>

    <div class="space-y-2 border-t border-[var(--border-subtle)] pt-2">
      <div class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('fieldGmFactsSet') }}</div>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfField :label="t('fieldGmFactKind')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="kind" size="xs" class="rounded-lg" :options="kindOptions" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactVisibility')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="visibility" size="xs" class="rounded-lg" :options="visibilityOptions" />
          </template>
        </DfField>
      </div>

      <DfField v-if="kind === 'ambient_light'" :label="t('fieldGmFactLevel')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect :id="id" v-model="ambientLevel" size="xs" class="rounded-lg" :options="ambientOptions" />
        </template>
      </DfField>

      <div v-else-if="kind === 'light_sources'" class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfField :label="t('fieldGmFactId')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="lightId" :placeholder="t('fieldGmFactIdPlaceholder')" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="lightLabel" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactRadius')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model.number="lightRadius" type="number" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactLevel')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="lightLevel" size="xs" class="rounded-lg" :options="lightOptions" />
          </template>
        </DfField>
      </div>

      <div v-else-if="kind === 'discovery_dc'" class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfField :label="t('fieldGmFactDc')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model.number="discoveryDc" type="number" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactReason')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="discoveryReason" class="h-8 text-xs" />
          </template>
        </DfField>
      </div>

      <div v-else-if="kind === 'object_effects' || kind === 'area_effects'" class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfField :label="t('fieldGmFactId')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="effectId" :placeholder="t('fieldGmFactIdPlaceholder')" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="effectLabel" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactEffect')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="effectCode" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField v-if="kind === 'area_effects'" :label="t('fieldGmFactRadius')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model.number="effectRadius" type="number" class="h-8 text-xs" />
          </template>
        </DfField>
      </div>

      <div v-else class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfField :label="t('fieldGmFactActor')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="senseActor" size="xs" class="rounded-lg" :options="actorOptions" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactCode')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="senseCode" :placeholder="t('fieldGmFactCodePlaceholder')" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactRange')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model.number="senseRange" type="number" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="senseLabel" class="h-8 text-xs" />
          </template>
        </DfField>
      </div>

      <DfButton
        size="xs"
        variant="primary"
        :disabled="!canSet"
        :loading="busy"
        data-testid="field-gm-facts-set"
        @click="submitSet"
      >
        {{ t('fieldGmFactsSetSubmit') }}
      </DfButton>
    </div>

    <div class="space-y-2 border-t border-[var(--border-subtle)] pt-2">
      <div class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('fieldGmFactsClearTitle') }}</div>
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
        <DfField :label="t('fieldGmFactKind')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="clearKind" size="xs" class="rounded-lg" :options="kindOptions" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactsClearFactId')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="clearFactId" class="h-8 text-xs" />
          </template>
        </DfField>
        <DfField :label="t('fieldGmFactReason')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="clearReason" class="h-8 text-xs" />
          </template>
        </DfField>
      </div>
      <DfButton
        size="xs"
        variant="outline"
        :disabled="busy"
        :loading="busy"
        data-testid="field-gm-facts-clear"
        @click="submitClear"
      >
        {{ t('fieldGmFactsClearSubmit') }}
      </DfButton>
    </div>
  </section>
</template>
