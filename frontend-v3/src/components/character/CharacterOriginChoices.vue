<script setup lang="ts">
import { computed, watch } from 'vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { parseTileChoices } from '@/pages/characters/characterOriginHelper'
import type { ChoiceRecord, TileChoice } from '@/pages/characters/characterOriginHelper'
import type { RuleAttrSpec } from './CharacterSheetForm.vue'

// Choices embedded in the PICKED origin tiles' prose (traits, grants, effects):
// each renders a prompt (enumerated options, or free text when the book leaves
// it to the table). Mechanical picks (+3 Agility, characteristic-of-choice
// bonuses) report their attribute delta upward so the parent can apply it.
// Picks re-emit pruned records when the tile selections change (cascade).
interface TileChoicePrompt extends TileChoice {
  id: string
  tile: string
}

const props = defineProps<{
  homeWorlds: Array<Record<string, unknown>>
  birthrights: Array<Record<string, unknown>>
  lureOptions: Array<{ label: string; effect: string; nameIdx: number }>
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
const emit = defineEmits<{ records: [Record<string, ChoiceRecord>] }>()
const { t } = useAppLocale()

const attrNames = computed(() => props.attrList.map(a => String(a.name ?? a.key)))

const tileChoices = computed<TileChoicePrompt[]>(() => {
  const out: TileChoicePrompt[] = []
  const add = (idPrefix: string, tile: string, texts: unknown[]) => {
    let n = 0
    for (const text of texts) {
      if (text == null || text === '') continue
      for (const ch of parseTileChoices(String(text), attrNames.value)) {
        out.push({ ...ch, id: `${idPrefix}:${n}`, tile })
        n += 1
      }
    }
  }
  const hw = props.homeWorlds.find(h => h.name === props.selHome)
  if (hw) add(`hw:${String(hw.name)}`, String(hw.name), (hw.traits ?? []) as unknown[])
  const br = props.birthrights.find(b => b.name === props.selBirth)
  if (br) {
    add(`br:${String(br.name)}`, String(br.name), [br.grants])
    add(`brs:${String(br.name)}`, String(br.name), [br.suffers])
  }
  if (props.selLure) {
    const opt = props.lureOptions.find(x => x.label === props.selLure)
    if (opt) add(`lv:${props.selLure}`, props.selLure, [opt.effect])
  }
  const tr = props.trials.find(x => x.name === props.selTrials)
  if (tr) add(`tr:${String(tr.name)}`, String(tr.name), (tr.traits ?? []) as unknown[])
  if (props.selMotiv) {
    const mo = props.motivations.find(m => m.name === props.selMotiv)
    if (mo) add(`mo:${props.selMotiv}`, props.selMotiv, [mo.effect])
  }
  return out
})

function choiceDelta(ch: TileChoicePrompt, pick: string): { key: string; delta: number } | null {
  const m = /^([+−–-])\s*(\d+)\s+(.+)$/.exec(pick.trim())
  if (m) {
    const delta = (m[1] === '+' ? 1 : -1) * Number(m[2])
    const attr = props.attrList.find(
      a => String(a.name).toLowerCase() === m[3].toLowerCase() || String(a.key).toLowerCase() === m[3].toLowerCase(),
    )
    return attr ? { key: String(attr.key), delta } : null
  }
  if (ch.bonus != null && ch.options.includes(pick)) {
    const attr = props.attrList.find(a => String(a.name) === pick)
    return attr ? { key: String(attr.key), delta: ch.bonus } : null
  }
  return null
}

function buildRecords(source: Record<string, string> = picks.value): Record<string, ChoiceRecord> {
  const records: Record<string, ChoiceRecord> = {}
  for (const c of tileChoices.value) {
    const p = source[c.id]
    if (!p) continue
    const dm = choiceDelta(c, p)
    records[c.id] = { label: c.label, pick: p, ...(dm ? { key: dm.key, delta: dm.delta } : {}) }
  }
  return records
}

function onPick(ch: TileChoicePrompt, value: unknown) {
  const v = String(value ?? '')
  const next = { ...picks.value }
  if (v) next[ch.id] = v
  else delete next[ch.id]
  picks.value = next
  // defineModel's getter reads the PROP — the new picks only land after the
  // parent round-trips, so build records from `next` explicitly.
  emit('records', buildRecords(next))
}

// Tile selections changed (cascade / re-pick) → re-emit pruned records so the
// parent never applies a delta for a tile that is no longer traced.
watch(tileChoices, () => {
  emit('records', buildRecords())
})
</script>

<template>
  <div v-if="tileChoices.length" class="space-y-2 border-t border-[var(--border-subtle)] pt-2">
    <span class="font-semibold text-[var(--text-secondary)]">{{ t('originChoices') }}</span>
    <div v-for="ch in tileChoices" :key="ch.id" class="space-y-1">
      <p class="text-[10px] leading-4 text-[var(--text-muted)]">{{ ch.tile }} — {{ ch.label }}</p>
      <DfSelect
        v-if="ch.options.length"
        :model-value="picks[ch.id] || ''"
        size="xs"
        @update:model-value="onPick(ch, $event)"
      >
        <option value="">—</option>
        <option v-for="o in ch.options" :key="o" :value="o">{{ o }}</option>
      </DfSelect>
      <DfInput
        v-else
        :model-value="picks[ch.id] || ''"
        @update:model-value="onPick(ch, $event)"
      />
    </div>
  </div>
</template>
