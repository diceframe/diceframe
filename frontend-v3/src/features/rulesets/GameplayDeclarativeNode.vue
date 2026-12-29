<script setup lang="ts">
// Legacy ruleset declarative renderer (6 controls). Frozen: no new components or
// surfaces; all new declarative UI uses features/views/ViewNode.vue. Convergence
// path: docs/plugins/VIEWS_CONTRACT_EN.md section 9.
import DfButton from '@/components/ui/DfButton.vue'

defineProps<{ node: Record<string, unknown> }>()
const emit = defineEmits<{ action: [payload: { name: string; arguments: Record<string, unknown> }] }>()

function children(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value)
    ? value.filter((item): item is Record<string, unknown> => !!item && typeof item === 'object')
    : []
}

function items(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}

function scalar(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value)
  return JSON.stringify(value)
}

function actionArgs(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}

function asNode(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}
</script>

<template>
  <div v-if="node.component === 'group'" class="space-y-2 py-1">
    <strong v-if="node.label" class="block text-xs font-semibold text-[var(--text-primary)]">{{ node.label }}</strong>
    <GameplayDeclarativeNode
      v-for="(child, index) in children(node.children)"
      :key="index"
      :node="child"
      @action="emit('action', $event)"
    />
  </div>

  <p v-else-if="node.component === 'text'" class="text-xs text-[var(--text-secondary)] leading-relaxed">
    <span v-if="node.label" class="font-medium text-[var(--text-primary)]">{{ node.label }}{{ node.projected_value !== undefined ? ': ' : '' }}</span>
    <span>{{ scalar(node.projected_value ?? node.value) }}</span>
  </p>

  <output v-else-if="node.component === 'value'" class="inline-flex items-center gap-1.5 text-xs font-mono text-[var(--accent-strong)]">
    <span v-if="node.label" class="font-sans text-[var(--text-muted)]">{{ node.label }}:</span>
    <span>{{ scalar(node.projected_value ?? node.value) }}</span>
  </output>

  <div v-else-if="node.component === 'progress'" class="space-y-1">
    <div class="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
      <span v-if="node.label">{{ node.label }}</span>
      <span class="font-mono">{{ Number(node.projected_value ?? node.value ?? 0) }} / {{ Number(node.max ?? 100) }}</span>
    </div>
    <div class="h-2 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
      <div
        class="h-full rounded-full bg-[var(--accent)] transition-all"
        :style="{ width: `${Math.max(0, Math.min(100, ((Number(node.projected_value ?? node.value ?? 0) - Number(node.min ?? 0)) / Math.max(1, Number(node.max ?? 100) - Number(node.min ?? 0))) * 100))}%` }"
      />
    </div>
  </div>

  <DfButton
    v-else-if="node.component === 'button'"
    size="xs"
    variant="outline"
    @click="emit('action', { name: String(node.action || ''), arguments: actionArgs(node.arguments) })"
  >
    {{ String(node.label || node.action || '') }}
  </DfButton>

  <ul v-else-if="node.component === 'list'" class="space-y-1.5 pl-4 list-disc text-xs text-[var(--text-secondary)]">
    <li v-for="(item, index) in items(node.projected_value ?? node.value)" :key="index">
      <GameplayDeclarativeNode
        v-if="item && typeof item === 'object' && !Array.isArray(item)"
        :node="asNode(item)"
        @action="emit('action', $event)"
      />
      <span v-else>{{ scalar(item) }}</span>
    </li>
  </ul>
</template>
