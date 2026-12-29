<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { parseRichText } from './richText'
import type { ViewActionBinding, ViewActionPayload, ViewNode } from './types'

const MAX_RENDER_DEPTH = 8

const props = withDefaults(defineProps<{
  node: ViewNode
  depth?: number
  busy?: boolean
}>(), {
  depth: 0,
  busy: false,
})

const emit = defineEmits<{
  action: [payload: ViewActionPayload]
  diagnostic: [code: string]
}>()

const { t } = useAppLocale()

const KNOWN = new Set([
  'text', 'rich_text', 'number', 'meter', 'list', 'table', 'card', 'badge',
  'button', 'select', 'dice_roll', 'group', 'value', 'progress',
])
const BADGE_TONES = new Set(['neutral', 'info', 'success', 'warning', 'danger'])

const component = computed(() => String(props.node?.component || ''))
const tooDeep = computed(() => props.depth > MAX_RENDER_DEPTH)

watch(component, (next) => {
  if (next && !KNOWN.has(next)) emit('diagnostic', `view_render_fallback:${next}`)
}, { immediate: true })

function asText(value: unknown): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return ''
}

function asNumber(value: unknown, fallback = 0): number {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return fallback
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
}

function isNode(value: unknown): value is ViewNode {
  return !!value && typeof value === 'object' && !Array.isArray(value)
    && typeof (value as ViewNode).component === 'string'
}

const legacyText = computed(() => {
  const label = asText(props.node.label)
  const value = asText(props.node.projected_value ?? props.node.value ?? props.node.text)
  return label && value && label !== value ? `${label}: ${value}` : (value || label)
})
const textValue = computed(() => {
  if (props.node.text !== undefined) return asText(props.node.text)
  return legacyText.value
})
const textVariantClass = computed(() => {
  if (props.node.variant === 'caption') return 'text-[11px] text-[var(--text-muted)]'
  if (props.node.variant === 'label') return 'text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]'
  return 'text-xs text-[var(--text-secondary)] leading-relaxed'
})
const richBlocks = computed(() => parseRichText(asText(props.node.text)))

const numberValue = computed(() => asNumber(props.node.projected_value ?? props.node.value, 0))
const numberText = computed(() => (props.node.signed && numberValue.value > 0 ? `+${numberValue.value}` : String(numberValue.value)))

const meterValue = computed(() => asNumber(props.node.projected_value ?? props.node.value, 0))
const meterMin = computed(() => asNumber(props.node.min, 0))
const meterMax = computed(() => asNumber(props.node.max, 100))
const meterPercent = computed(() => {
  const span = Math.max(1, meterMax.value - meterMin.value)
  return Math.max(0, Math.min(100, ((meterValue.value - meterMin.value) / span) * 100))
})

const childNodes = computed(() => (tooDeep.value ? [] : asArray(props.node.children).filter(isNode)))
const listEntries = computed(() => asArray(props.node.items).map((item) => {
  if (isNode(item)) return { node: item }
  const record = asRecord(item)
  return {
    text: asText(record.projected_value ?? record.value ?? record.text ?? item),
  }
}))
const groupTitle = computed(() => asText(props.node.title ?? props.node.label))
const tableColumns = computed(() => asArray(props.node.columns).map(asText))
const tableRows = computed(() => asArray(props.node.rows).map(row => asArray(row).map(asText)))

const badgeTone = computed(() => {
  const tone = String(props.node.tone || 'neutral')
  return (BADGE_TONES.has(tone) ? tone : 'neutral') as 'neutral' | 'info' | 'success' | 'warning' | 'danger'
})
const buttonLabel = computed(() => asText(props.node.label))
const selectLabel = computed(() => asText(props.node.label))
const selectAriaLabel = computed(() => selectLabel.value || t('views.selectLabel'))
const selectModel = ref('')
const selectOptions = computed(() => [
  { value: '', label: t('views.selectPlaceholder'), disabled: true },
  ...asArray(props.node.options)
    .map(option => ({ value: asText(asRecord(option).value), label: asText(asRecord(option).label) }))
    .filter(option => option.value),
])

function actionBinding(): ViewActionBinding | null {
  const raw = asRecord(props.node.action)
  if (!raw.type) {
    if (typeof props.node.action === 'string' && props.node.action) {
      return { type: 'intent', name: props.node.action, arguments: asRecord(props.node.arguments) }
    }
    return null
  }
  return raw as unknown as ViewActionBinding
}

function emitAction(extra: Record<string, unknown> = {}) {
  if (props.busy) return
  const base = actionBinding()
  if (!base) return
  if (base.type === 'mechanics.action') {
    emit('action', { ...base, params: { ...(base.params || {}), ...extra } })
    return
  }
  emit('action', { ...base, arguments: { ...(base.arguments || {}), ...extra } })
}

async function onSelectChange(value: string | number) {
  const next = String(value ?? '')
  if (!next) return
  selectModel.value = next
  emitAction({ value: next })
  // Reset after Vue flushes the controlled value so picking the same option
  // again reliably emits another update event.
  await nextTick()
  selectModel.value = ''
}
</script>

<template>
  <div v-if="tooDeep" class="rounded-lg border border-dashed border-[var(--border-subtle)] px-3 py-2 text-xs text-[var(--text-muted)]">
    {{ t('views.depthLimit') }}
  </div>

  <p v-else-if="component === 'text'" :class="textVariantClass">{{ textValue }}</p>

  <p v-else-if="component === 'value'" class="text-xs text-[var(--text-secondary)]">{{ legacyText }}</p>

  <div v-else-if="component === 'rich_text'" class="text-xs leading-relaxed text-[var(--text-secondary)] space-y-1">
    <template v-for="(block, blockIndex) in richBlocks" :key="blockIndex">
      <ul v-if="block.kind === 'list'" class="pl-4 list-disc space-y-0.5">
        <li v-for="(tokens, lineIndex) in block.items" :key="lineIndex">
          <template v-for="(token, tokenIndex) in tokens" :key="tokenIndex">
            <strong v-if="token.type === 'bold'" class="font-semibold text-[var(--text-primary)]">{{ token.text }}</strong>
            <em v-else-if="token.type === 'italic'" class="italic">{{ token.text }}</em>
            <code v-else-if="token.type === 'code'" class="px-1 rounded bg-[var(--bg-surface-3)] font-mono text-[11px]">{{ token.text }}</code>
            <template v-else>{{ token.text }}</template>
          </template>
        </li>
      </ul>
      <p v-else>
        <template v-for="(token, tokenIndex) in block.tokens" :key="tokenIndex">
          <strong v-if="token.type === 'bold'" class="font-semibold text-[var(--text-primary)]">{{ token.text }}</strong>
          <em v-else-if="token.type === 'italic'" class="italic">{{ token.text }}</em>
          <code v-else-if="token.type === 'code'" class="px-1 rounded bg-[var(--bg-surface-3)] font-mono text-[11px]">{{ token.text }}</code>
          <template v-else>{{ token.text }}</template>
        </template>
      </p>
    </template>
  </div>

  <div v-else-if="component === 'number'" class="inline-flex items-center gap-1.5 text-xs">
    <span v-if="node.label" class="text-[var(--text-muted)]">{{ asText(node.label) }}</span>
    <span class="font-mono font-semibold text-[var(--accent-strong)]">{{ numberText }}</span>
  </div>

  <div v-else-if="component === 'meter' || component === 'progress'" class="space-y-1">
    <div class="flex items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
      <span v-if="node.label">{{ asText(node.label) }}</span>
      <span class="font-mono">{{ meterValue }} / {{ meterMax }}</span>
    </div>
    <DfProgressBar :percent="meterPercent" :label="asText(node.label)" />
  </div>

  <div v-else-if="component === 'list'" class="space-y-1">
    <p v-if="node.label" class="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">{{ asText(node.label) }}</p>
    <component
      :is="node.ordered ? 'ol' : 'ul'"
      :class="node.ordered ? 'pl-4 list-decimal space-y-1' : 'pl-4 list-disc space-y-1'"
    >
      <li v-for="(entry, index) in listEntries" :key="index" class="text-xs text-[var(--text-secondary)]">
        <ViewNode
          v-if="entry.node"
          :node="entry.node"
          :depth="depth + 1"
          :busy="busy"
          @action="emit('action', $event)"
          @diagnostic="emit('diagnostic', $event)"
        />
        <template v-else>{{ entry.text }}</template>
      </li>
    </component>
  </div>

  <div v-else-if="component === 'table'" class="space-y-1.5 overflow-x-auto">
    <p v-if="node.label" class="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">{{ asText(node.label) }}</p>
    <table class="w-full text-xs border-collapse">
      <thead v-if="tableColumns.length">
        <tr>
          <th v-for="(column, index) in tableColumns" :key="index" class="text-left font-semibold text-[var(--text-primary)] border-b border-[var(--border-subtle)] px-2 py-1">
            {{ column }}
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, rowIndex) in tableRows" :key="rowIndex">
          <td v-for="(cell, cellIndex) in row" :key="cellIndex" class="text-[var(--text-secondary)] border-b border-[var(--border-subtle)]/60 px-2 py-1">
            {{ cell }}
          </td>
        </tr>
      </tbody>
    </table>
  </div>

  <div v-else-if="component === 'card' || component === 'group'" :class="component === 'group' ? 'space-y-2 py-1' : 'rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2'">
    <div v-if="groupTitle || node.badge" class="flex items-center justify-between gap-2">
      <strong v-if="groupTitle" class="text-sm font-semibold text-[var(--text-primary)]">{{ groupTitle }}</strong>
      <DfBadge v-if="node.badge" variant="accent">{{ asText(node.badge) }}</DfBadge>
    </div>
    <ViewNode
      v-for="(child, index) in childNodes"
      :key="index"
      :node="child"
      :depth="depth + 1"
      :busy="busy"
      @action="emit('action', $event)"
      @diagnostic="emit('diagnostic', $event)"
    />
    <p v-if="node.footer" class="text-[11px] text-[var(--text-muted)]">{{ asText(node.footer) }}</p>
  </div>

  <DfBadge v-else-if="component === 'badge'" :variant="badgeTone">{{ asText(node.label) }}</DfBadge>

  <DfButton
    v-else-if="component === 'button'"
    size="xs"
    variant="outline"
    :disabled="busy || Boolean(node.disabled)"
    :loading="busy"
    @click="emitAction()"
  >
    {{ buttonLabel }}
  </DfButton>

  <div v-else-if="component === 'select'" class="flex items-center gap-2">
    <span v-if="selectLabel" class="text-[11px] text-[var(--text-muted)]">{{ selectLabel }}</span>
    <DfSelect
      size="xs"
      :model-value="selectModel"
      :disabled="busy"
      :options="selectOptions"
      :aria-label="selectAriaLabel"
      @update:model-value="onSelectChange"
    />
  </div>

  <div v-else-if="component === 'dice_roll'" class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-1 text-xs">
    <span v-if="node.label" class="text-[var(--text-muted)]">{{ asText(node.label) }}</span>
    <span v-if="node.notation" class="font-mono text-[var(--text-muted)]">{{ asText(node.notation) }}</span>
    <strong v-if="node.value !== undefined && node.value !== null" class="font-mono text-[var(--accent-strong)]">{{ asText(node.value) }}</strong>
  </div>

  <div v-else class="rounded-lg border border-dashed border-[var(--border-subtle)] px-3 py-2 text-xs text-[var(--text-muted)]">
    {{ t('views.unsupportedComponent', { component }) }}
  </div>
</template>
