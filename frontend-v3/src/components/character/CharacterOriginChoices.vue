<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { Dices } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'
import { rollDiceFormula } from '@/pages/characters/characterSchemaHelper'
import type { ChoiceRecord } from '@/pages/characters/characterOriginHelper'
import type { RuleAttrSpec } from './CharacterSheetForm.vue'

interface GrantChoicePrompt {
  id: string
  tile: string
  grant: any
  label: string
  type: string
  options: string[]
  isInteractive: boolean
  // For skill-descriptor: the skill family (e.g. "Forbidden Lore")
  family?: string
  // For points: the resource and amount (e.g. "insanity", "1d5")
  resource?: string
  amount?: string
  // The raw options array (for choice-of-n, these are grant objects)
  rawOptions?: Array<Record<string, unknown>>
}

interface GrantApply {
  id: string
  type: string
  label: string
  result: unknown
}

const props = defineProps<{
  homeWorlds: Array<Record<string, unknown>>
  birthrights: Array<Record<string, unknown>>
  lureOptions: Array<Record<string, unknown>>
  trials: Array<Record<string, unknown>>
  motivations: Array<Record<string, unknown>>
  selHome: string
  selBirth: string
  selLure: string
  selTrials: string
  selMotiv: string
  attrList: RuleAttrSpec[]
}>()

const picks = defineModel<Record<string, string>>({ required: true })
const emit = defineEmits<{
  records: [Record<string, ChoiceRecord>]
  grantApplied: [GrantApply]
}>()
const { t } = useAppLocale()

// Per-grant state for interactive types
const specialtyInput = ref<Record<string, string>>({}) // grantId -> specialty name
const pointsRolled = ref<Record<string, number>>({}) // grantId -> rolled amount
const pointsRolledResource = ref<Record<string, string>>({}) // grantId -> resource name

// Track which choice-of-n option is currently being resolved
const resolvingOption = ref<{ grantId: string; option: Record<string, unknown> } | null>(null)

const grantPrompts = computed<GrantChoicePrompt[]>(() => {
  const out: GrantChoicePrompt[] = []

  const addGrant = (idPrefix: string, tile: string, grant: Record<string, unknown>, index: number) => {
    const grantType = String(grant.type ?? '')
    const grantLabel = String(grant.label ?? grant.type)
    const params = (grant.params as Record<string, unknown> | undefined) ?? {}

    // Extract type-specific fields for interactive rendering
    const family = String(params.family ?? '')
    const resource = String(params.resource ?? '')
    const amount = String(params.amount ?? '')

    const attrNameFor = (key: string) =>
      props.attrList.find(a => String(a.key).toLowerCase() === key.toLowerCase())?.name ?? key
    const optionLabel = (o: Record<string, unknown>): string => {
      const p = (o.params as Record<string, unknown> | undefined) ?? {}
      if (String(o.type) === 'characteristic-mod' && p.characteristic != null && p.delta != null) {
        return `${Number(p.delta) >= 0 ? '+' : ''}${p.delta} ${attrNameFor(String(p.characteristic))}`
      }
      if (String(o.type) === 'contact' && p.subject != null) return String(p.subject)
      return String(o.label ?? p.name ?? o.type ?? '')
    }

    if (grantType === 'choice-of-n') {
      const raw = (params.options ?? grant.options) as Array<Record<string, unknown>> | undefined
      const options = (raw ?? []).map(o => ({
        id: `${idPrefix}:${index}:${String(o.type)}:${optionLabel(o)}`,
        label: optionLabel(o),
        type: String(o.type ?? ''),
        params: o.params ?? {},
        source: String(o.source ?? ''),
      }))

      out.push({
        id: `${idPrefix}:${index}`,
        tile,
        grant,
        label: grantLabel,
        type: grantType,
        options: options.map(o => o.label),
        rawOptions: options,
        isInteractive: true,
      })
    } else if (grantType === 'characteristic-mod' && Array.isArray(params.choices)) {
      // "+3 of a characteristic of choice" — prompt with the attribute names.
      const choices = params.choices as Array<{ characteristic: string; delta: number }>
      out.push({
        id: `${idPrefix}:${index}`,
        tile,
        grant,
        label: grantLabel,
        type: grantType,
        options: choices.map(c => attrNameFor(c.characteristic)),
        rawOptions: choices.map(c => ({ type: 'characteristic-mod', params: { characteristic: c.characteristic, delta: c.delta } })),
        isInteractive: true,
      })
    } else if (grantType === 'skill-descriptor') {
      // skill-descriptor: player picks a specialty for the skill family
      out.push({
        id: `${idPrefix}:${index}`,
        tile,
        grant,
        label: grantLabel,
        type: grantType,
        options: [],
        isInteractive: true,
        family,
      })
    } else if (grantType === 'points') {
      // points: roll the dice for the resource (e.g. 1d5 insanity)
      out.push({
        id: `${idPrefix}:${index}`,
        tile,
        grant,
        label: grantLabel,
        type: grantType,
        options: [],
        isInteractive: true,
        resource,
        amount,
      })
    } else {
      out.push({
        id: `${idPrefix}:${index}`,
        tile,
        grant,
        label: grantLabel,
        type: grantType,
        options: [],
        isInteractive: false,
      })
    }
  }

  const processTile = (tileName: string, tiles: Array<Record<string, unknown>> | undefined, idPrefix: string) => {
    const tile = tiles?.find(t => String(t.name) === tileName)
    if (tile && Array.isArray(tile.grants)) {
      ;(tile.grants as Array<Record<string, unknown>>).forEach((g, i) => addGrant(idPrefix, tileName, g, i))
    }
  }

  if (props.selHome) processTile(props.selHome, props.homeWorlds, 'hw')
  if (props.selBirth) processTile(props.selBirth, props.birthrights, 'br')
  if (props.selLure) {
    const opt = props.lureOptions.find(x => x.label === props.selLure)
    if (opt) processTile((opt.label as string), [opt as Record<string, unknown>], 'lv')
  }
  if (props.selTrials) processTile(props.selTrials, props.trials, 'tr')
  if (props.selMotiv) {
    const mo = props.motivations.find(m => m.name === props.selMotiv)
    if (mo) processTile(props.selMotiv, [mo], 'mo')
  }

  return out
})

// Choice delta: compute attribute delta from a pick
function choiceDelta(ch: GrantChoicePrompt, pick: string): { key: string; delta: number } | null {
  // For choice-of-n, the pick is one of the options. Look up the sub-grant to find its delta.
  if (ch.type === 'choice-of-n') {
    const chosenOption = (ch.rawOptions ?? [])?.find(
      (o: any) => String(o.label ?? o.type ?? '') === pick
    )
    const chosenParams = (chosenOption?.params ?? {}) as Record<string, unknown>
    if (chosenParams.characteristic != null && chosenParams.delta != null) {
      return { key: String(chosenParams.characteristic), delta: Number(chosenParams.delta) }
    }
    return null
  }

  // For characteristic-mod with choices, the pick is a characteristic name
  if (ch.type === 'characteristic-mod' && (ch.grant.params as Record<string, unknown> | undefined)?.choices) {
    const choice = ((ch.grant.params as Record<string, unknown>).choices as Array<{ characteristic: string; delta: number }> | undefined)?.find(
      c => String(c.characteristic) === pick
        || props.attrList.find(a => String(a.key).toLowerCase() === c.characteristic.toLowerCase())?.name === pick
    )
    if (choice) {
      return { key: choice.characteristic, delta: choice.delta }
    }
    return null
  }

  // For other grant types, the pick is free text. Parse it for attribute delta.
  const m = /^([+−–-])\s*(\d+)\s+(.+)$/.exec(pick.trim())
  if (m) {
    const delta = (m[1] === '+' ? 1 : -1) * Number(m[2])
    const attr = props.attrList.find(
      a =>
        String(a.name).toLowerCase() === m[3].toLowerCase() ||
        String(a.key).toLowerCase() === m[3].toLowerCase(),
    )
    return attr ? { key: String(attr.key), delta } : null
  }

  return null
}

function buildRecords(source: Record<string, string> = picks.value): Record<string, ChoiceRecord> {
  const records: Record<string, ChoiceRecord> = {}
  for (const ch of grantPrompts.value) {
    const p = source[ch.id]
    if (!p) continue
    const dm = choiceDelta(ch, p)
    records[ch.id] = { label: ch.label, pick: p, ...(dm ? { key: dm.key, delta: dm.delta } : {}) }
  }
  return records
}

function onPick(ch: GrantChoicePrompt, value: unknown) {
  const v = String(value ?? '')
  const next = { ...picks.value }
  if (v) next[ch.id] = v
  else delete next[ch.id]
  picks.value = next

  // If this is a choice-of-n and the picked option is an interactive grant type,
  // start resolving it instead of just recording the pick.
  if (ch.type === 'choice-of-n' && v) {
    const chosenOption = (ch.rawOptions ?? (ch.grant.options as Array<Record<string, unknown>> | undefined))?.find(
      (o: any) => String(o.label ?? o.type ?? '') === v
    )
    if (chosenOption) {
      const optType = String(chosenOption.type ?? '')
      if (optType === 'skill-descriptor' || optType === 'skill-level-up' || optType === 'points') {
        // Start resolving this interactive option
        resolvingOption.value = { grantId: ch.id, option: chosenOption }
        // Don't record the pick yet - wait for resolution to complete
        return
      }
    }
  }

  emit('records', buildRecords(next))
}

/** Cancel resolving an interactive option and record the pick as-is. */
function cancelResolution() {
  resolvingOption.value = null
}

/** Apply a skill-descriptor grant: add the skill with the chosen specialty to the sheet. */
function applySkillDescriptor(ch: GrantChoicePrompt, opt: Record<string, unknown>) {
  const specialty = specialtyInput.value[ch.id]?.trim()
  if (!specialty) return
  const params = (opt.params as Record<string, unknown> | undefined) ?? {}
  const family = String(params.family ?? ch.family ?? '')
  const governing = String(params.governing ?? 'int')
  const training = String(params.training ?? 'trained')
  const name = `${family} (${specialty})`

  emit('grantApplied', {
    id: ch.id,
    type: 'skill-descriptor',
    label: `${name} (${training})`,
    result: { name, governing, training, family, specialty },
  })

  // Clear the input and resolution state after applying
  const next = { ...specialtyInput.value }
  delete next[ch.id]
  specialtyInput.value = next
  resolvingOption.value = null
}

/** Roll a points grant and emit the result. */
function rollPoints(ch: GrantChoicePrompt, opt: Record<string, unknown>) {
  const params = (opt.params as Record<string, unknown> | undefined) ?? {}
  const amount = String(params.amount ?? ch.amount ?? '1d5')
  const rolled = rollDiceFormula(amount) ?? 0
  const resource = String(params.resource ?? ch.resource ?? 'unknown')

  pointsRolled.value[ch.id] = rolled
  pointsRolledResource.value[ch.id] = resource

  emit('grantApplied', {
    id: ch.id,
    type: 'points',
    label: `${resource.charAt(0).toUpperCase() + resource.slice(1)} +${rolled}`,
    result: { resource, amount, rolled },
  })

  resolvingOption.value = null
}

/** Apply a non-interactive option from a choice-of-n. */
function applyNonInteractiveOption(ch: GrantChoicePrompt, opt: Record<string, unknown>) {
  const type = String(opt.type ?? '')
  const params = (opt.params as Record<string, unknown> | undefined) ?? {}
  const label = String(opt.label ?? opt.type ?? type)

  emit('grantApplied', {
    id: ch.id,
    type,
    label,
    result: { ...params },
  })

  resolvingOption.value = null
}

// Tile selections changed (cascade / re-pick) → re-emit pruned records so the
// parent never applies a delta for a tile that is no longer traced.
watch(grantPrompts, () => {
  emit('records', buildRecords())
})
</script>

<template>
  <div v-if="grantPrompts.length" class="space-y-2 border-t border-[var(--border-subtle)] pt-2">
    <span class="font-semibold text-[var(--text-secondary)]">{{ t('originChoices') }}</span>
    <div v-for="ch in grantPrompts" :key="ch.id" class="space-y-1">
      <p class="text-[10px] leading-4 text-[var(--text-muted)]">{{ ch.tile }} — {{ ch.label }}</p>

      <!-- If we're resolving an interactive option from a choice-of-n, show that UI instead -->
      <div v-if="resolvingOption && resolvingOption.grantId === ch.id" class="space-y-1">
        <div v-if="resolvingOption.option.type === 'skill-descriptor'" class="space-y-1">
          <DfInput
            v-model="specialtyInput[ch.id]"
            :placeholder="`${(resolvingOption.option.params as any)?.family ?? ch.family ?? ''} specialty`"
            size="xs"
          />
          <div class="flex items-center gap-2 mt-2">
            <DfButton
              size="xs"
              :disabled="!specialtyInput[ch.id]?.trim()"
              @click="applySkillDescriptor(ch, resolvingOption.option)"
            >
              {{ t('addSkill') }}
            </DfButton>
            <DfButton size="xs" variant="outline" @click="cancelResolution">Cancel</DfButton>
          </div>
        </div>
        <div v-else-if="resolvingOption.option.type === 'points'" class="space-y-1">
          <div class="flex items-center gap-2">
            <DfButton
              size="xs"
              @click="rollPoints(ch, resolvingOption.option)"
            >
              <span class="flex items-center gap-1"><Dices class="h-3 w-3" /> {{ t('rollDice') }}</span>
            </DfButton>
            <span v-if="pointsRolled[ch.id] !== undefined" class="text-[10px] font-mono text-[var(--text-secondary)]">
              {{ pointsRolledResource[ch.id] }} +{{ pointsRolled[ch.id] }}
            </span>
          </div>
          <DfButton size="xs" variant="outline" @click="cancelResolution" class="mt-1">Done</DfButton>
        </div>
        <div v-else-if="resolvingOption.option.type === 'skill-level-up'" class="space-y-1">
          <p class="text-[10px] text-[var(--text-muted)]">Select a skill to increase</p>
          <!-- Skill level-up would need a skill selector; for now apply directly -->
          <DfButton size="xs" @click="applyNonInteractiveOption(ch, resolvingOption.option)">
            Apply
          </DfButton>
          <DfButton size="xs" variant="outline" @click="cancelResolution">Cancel</DfButton>
        </div>
        <div v-else class="space-y-1">
          <DfButton size="xs" @click="applyNonInteractiveOption(ch, resolvingOption.option)">
            Apply {{ resolvingOption.option.label ?? resolvingOption.option.type }}
          </DfButton>
          <DfButton size="xs" variant="outline" @click="cancelResolution">Cancel</DfButton>
        </div>
      </div>

      <!-- choice-of-n / characteristic-of-choice: pick one option from a dropdown -->
      <DfSelect
        v-else-if="ch.options.length"
        v-model="picks[ch.id]"
        size="xs"
        @update:model-value="onPick(ch, $event)"
      >
        <option value="">—</option>
        <option v-for="o in ch.options" :key="o" :value="o">{{ o }}</option>
      </DfSelect>

      <!-- skill-descriptor: standalone (not inside choice-of-n) -->
      <div v-else-if="ch.type === 'skill-descriptor'" class="space-y-1">
        <DfInput
          v-model="specialtyInput[ch.id]"
          :placeholder="`${ch.family} specialty`"
          size="xs"
        />
        <DfButton
          size="xs"
          :disabled="!specialtyInput[ch.id]?.trim()"
          @click="applySkillDescriptor(ch, ch.grant)"
        >
          {{ t('addSkill') }}
        </DfButton>
      </div>

      <!-- points: standalone (not inside choice-of-n) -->
      <div v-else-if="ch.type === 'points'" class="space-y-1">
        <div class="flex items-center gap-2">
          <DfButton
            size="xs"
            @click="rollPoints(ch, ch.grant)"
          >
            <span class="flex items-center gap-1"><Dices class="h-3 w-3" /> {{ t('rollDice') }}</span>
          </DfButton>
          <span v-if="pointsRolled[ch.id] !== undefined" class="text-[10px] font-mono text-[var(--text-muted)]">
            {{ pointsRolledResource[ch.id] }} +{{ pointsRolled[ch.id] }}
          </span>
        </div>
      </div>

      <!-- Free text pick for other interactive grant types -->
      <DfInput
        v-else-if="ch.isInteractive"
        v-model="picks[ch.id]"
        @update:model-value="onPick(ch, $event)"
        size="xs"
      />
    </div>
  </div>
</template>