<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Code2, GitBranch, Link2, List, Plus, Sparkles, Star, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import {
  computeSceneFlowLayout,
  normalizeSceneNodes,
  SCENE_CARD_H,
  SCENE_CARD_W,
  type SceneTransition,
} from '@/features/creator/sceneFlowLayout'
import { useAppLocale } from '@/lib/i18n'

const emit = defineEmits<{
  'ask-ai': [prompt: string]
}>()

const content = defineModel<string>({ required: true })
const { t } = useAppLocale()

const mode = ref<'canvas' | 'list' | 'source'>(typeof window !== 'undefined' && window.innerWidth < 768 ? 'list' : 'canvas')
const selectedNodeId = ref('')
const doc = ref<Record<string, unknown>>({})
const parseError = ref('')
let lastCommitted = ''

function syncFromContent(raw: string) {
  parseError.value = ''
  try {
    const parsed = JSON.parse(raw || '{}') as unknown
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      doc.value = parsed as Record<string, unknown>
    } else {
      parseError.value = t('invalidJsonFile')
    }
  } catch {
    parseError.value = t('invalidJsonFile')
  }
}

watch(content, (next) => {
  if (next === lastCommitted) return
  syncFromContent(next)
}, { immediate: true })

function commit(next: Record<string, unknown>) {
  doc.value = next
  const serialized = `${JSON.stringify(next, null, 2)}\n`
  lastCommitted = serialized
  content.value = serialized
}

const nodes = computed(() => normalizeSceneNodes(doc.value))
const startIds = computed<string[]>(() =>
  Array.isArray(doc.value.start_node_ids) ? (doc.value.start_node_ids as unknown[]).map(String) : [],
)
const layout = computed(() => computeSceneFlowLayout(nodes.value, startIds.value))

watch(nodes, (list) => {
  if (!list.length) {
    selectedNodeId.value = ''
    return
  }
  if (!list.some(n => n.id === selectedNodeId.value)) {
    selectedNodeId.value = list[0]!.id
  }
}, { immediate: true })

const selectedIdx = computed(() => nodes.value.findIndex(n => n.id === selectedNodeId.value))
const selectedNode = computed(() => (selectedIdx.value >= 0 ? nodes.value[selectedIdx.value]! : null))

function rawNodesCopy(): Array<Record<string, unknown>> {
  const raw = Array.isArray(doc.value.nodes) ? (doc.value.nodes as Array<Record<string, unknown>>) : []
  return raw.map(item => ({ ...item }))
}

function updateSelectedField(field: string, value: unknown) {
  if (selectedIdx.value < 0) return
  const list = rawNodesCopy()
  list[selectedIdx.value] = { ...list[selectedIdx.value], [field]: value }
  commit({ ...doc.value, nodes: list })
}

function toggleStart(nodeId: string) {
  const current = new Set(startIds.value)
  if (current.has(nodeId)) current.delete(nodeId)
  else current.add(nodeId)
  commit({ ...doc.value, start_node_ids: [...current] })
}

function addSceneNode(connectFromId = '') {
  const id = `scene_${Date.now().toString(36).slice(-4)}`
  const list = rawNodesCopy()
  list.push({ id, type: 'scene', name: t('creatorSceneNewTitle'), description: '', transitions: [] })
  if (connectFromId) {
    const parentIdx = list.findIndex(n => String(n.id || '') === connectFromId)
    if (parentIdx >= 0) {
      const prevTrans = Array.isArray(list[parentIdx]!.transitions) ? [...(list[parentIdx]!.transitions as unknown[])] : []
      prevTrans.push({ to: id, label: '' })
      list[parentIdx] = { ...list[parentIdx], transitions: prevTrans }
    }
  }
  const starts = startIds.value.length ? startIds.value : [id]
  commit({ ...doc.value, start_node_ids: starts, nodes: list })
  selectedNodeId.value = id
}

function removeSelectedNode() {
  if (selectedIdx.value < 0 || !selectedNode.value) return
  const removedId = selectedNode.value.id
  const list = rawNodesCopy()
    .filter((_, i) => i !== selectedIdx.value)
    .map((item) => {
      if (!Array.isArray(item.transitions)) return item
      return {
        ...item,
        transitions: (item.transitions as Array<unknown>).filter((tr) => {
          if (typeof tr === 'string') return tr !== removedId
          return !(tr && typeof tr === 'object' && String((tr as Record<string, unknown>).to || '') === removedId)
        }),
      }
    })
  const nextStarts = startIds.value.filter(id => id !== removedId)
  commit({ ...doc.value, start_node_ids: nextStarts, nodes: list })
}

function toggleTransition(targetId: string) {
  if (selectedIdx.value < 0 || !selectedNode.value) return
  const list = rawNodesCopy()
  const existing: SceneTransition[] = [...selectedNode.value.transitions]
  const foundIdx = existing.findIndex(tr => tr.to === targetId)
  if (foundIdx >= 0) existing.splice(foundIdx, 1)
  else existing.push({ to: targetId })
  list[selectedIdx.value] = { ...list[selectedIdx.value], transitions: existing }
  commit({ ...doc.value, nodes: list })
}

function updateTransitionLabel(targetId: string, label: string) {
  if (selectedIdx.value < 0 || !selectedNode.value) return
  const list = rawNodesCopy()
  const existing = selectedNode.value.transitions.map(tr => (tr.to === targetId ? { ...tr, label } : tr))
  list[selectedIdx.value] = { ...list[selectedIdx.value], transitions: existing }
  commit({ ...doc.value, nodes: list })
}

function typeBadgeClass(type: string): string {
  if (type === 'encounter') return 'bg-[var(--danger-soft)] text-[var(--danger)]'
  if (type === 'npc') return 'bg-[var(--success-soft)] text-[var(--success)]'
  return 'bg-[var(--accent-soft)] text-[var(--accent-strong)]'
}
</script>

<template>
  <div class="space-y-3 text-xs" data-testid="creator-scene-flow-canvas">
    <!-- Toolbar -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="inline-flex max-w-full overflow-x-auto df-no-scrollbar rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 gap-0.5">
        <button
          type="button"
          class="h-7 px-2.5 rounded-md inline-flex shrink-0 whitespace-nowrap items-center gap-1 cursor-pointer"
          :class="mode === 'canvas' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="mode = 'canvas'"
        >
          <GitBranch class="h-3.5 w-3.5" />
          <span>{{ t('creatorFlowCanvasMode') }}</span>
        </button>
        <button
          type="button"
          class="h-7 px-2.5 rounded-md inline-flex shrink-0 whitespace-nowrap items-center gap-1 cursor-pointer"
          :class="mode === 'list' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="mode = 'list'"
        >
          <List class="h-3.5 w-3.5" />
          <span>{{ t('creatorFlowListMode') }}</span>
        </button>
        <button
          type="button"
          class="h-7 px-2.5 rounded-md inline-flex shrink-0 whitespace-nowrap items-center gap-1 cursor-pointer"
          :class="mode === 'source' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="mode = 'source'"
        >
          <Code2 class="h-3.5 w-3.5" />
          <span>{{ t('creatorSourceMode') }}</span>
        </button>
      </div>

      <div class="flex items-center gap-1.5">
        <DfButton size="xs" variant="accent-soft" @click="addSceneNode(selectedNode?.id || '')">
          <Plus class="h-3.5 w-3.5" />
          <span>{{ selectedNode ? t('creatorSceneAddBranch') : t('creatorSceneAddNode') }}</span>
        </DfButton>
        <DfButton
          size="xs"
          variant="outline"
          @click="emit('ask-ai', t('creatorSceneAiExpandPrompt', { name: selectedNode?.name || selectedNode?.id || '' }))"
        >
          <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('creatorAskAiExpandScene') }}</span>
        </DfButton>
      </div>
    </div>

    <div v-if="parseError" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger-soft)]/50 p-3 text-[var(--danger)]">
      {{ parseError }}
    </div>

    <!-- Source JSON Mode -->
    <DfTextarea
      v-else-if="mode === 'source'"
      v-model="content"
      :rows="20"
      :aria-label="t('creatorSourceMode')"
      class="bg-[var(--bg-canvas)]/80 p-3.5 font-mono text-xs"
    />

    <!-- Visual Canvas / Card List + Selected Node Inspector -->
    <div v-else class="space-y-3">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField for-id="creator-scene-adventure-title" :label="t('creatorAdventureTitle')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" :model-value="String(doc.name || '')" @update:model-value="commit({ ...doc, name: String($event) })" />
          </template>
        </DfField>
        <DfField for-id="creator-scene-description" :label="t('description')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" :model-value="String(doc.summary || doc.description || '')" @update:model-value="commit({ ...doc, summary: String($event) })" />
          </template>
        </DfField>
      </div>

      <!-- Interactive SVG + Card Flow Canvas -->
      <div
        v-if="mode === 'canvas'"
        class="relative overflow-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 min-h-[260px] max-h-[380px]"
      >
        <div
          class="relative"
          :style="{ width: `${layout.width}px`, height: `${layout.height}px` }"
        >
          <svg
            :width="layout.width"
            :height="layout.height"
            class="absolute inset-0 pointer-events-none"
          >
            <defs>
              <marker id="df-flow-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent-strong)" />
              </marker>
            </defs>
            <g v-for="edge in layout.edges" :key="edge.id">
              <path
                :d="edge.pathD"
                fill="none"
                stroke="var(--accent-strong)"
                stroke-opacity="0.65"
                stroke-width="2"
                marker-end="url(#df-flow-arrow)"
              />
              <text
                v-if="edge.label"
                :x="edge.midX"
                :y="edge.midY"
                text-anchor="middle"
                fill="var(--text-muted)"
                font-size="10"
              >
                {{ edge.label.slice(0, 18) }}
              </text>
            </g>
          </svg>

          <button
            v-for="item in layout.nodes"
            :key="item.node.id"
            type="button"
            class="absolute rounded-xl border p-2.5 text-left transition-all cursor-pointer flex flex-col justify-between bg-[var(--bg-surface-1)]/95 shadow-sm"
            :class="selectedNodeId === item.node.id
              ? 'border-[var(--accent-strong)] ring-2 ring-[var(--accent-soft)]'
              : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]'"
            :style="{
              left: `${item.x}px`,
              top: `${item.y}px`,
              width: `${SCENE_CARD_W}px`,
              height: `${SCENE_CARD_H}px`,
            }"
            @click="selectedNodeId = item.node.id"
          >
            <div class="flex items-center justify-between gap-1.5">
              <span class="px-1.5 py-0.5 rounded text-[9.5px] font-semibold uppercase" :class="typeBadgeClass(item.node.type)">
                {{ item.node.type }}
              </span>
              <div class="flex items-center gap-1">
                <Star v-if="item.isStart" class="h-3.5 w-3.5 text-[var(--warning)] fill-current" :title="t('creatorSceneStartNode')" />
                <AlertTriangle v-if="item.isUnreachable" class="h-3.5 w-3.5 text-[var(--danger)]" :title="t('creatorSceneUnreachable')" />
              </div>
            </div>
            <div class="font-semibold text-[var(--text-primary)] truncate">
              {{ item.node.name || item.node.id }}
            </div>
            <p class="text-[10.5px] text-[var(--text-muted)] line-clamp-2 leading-snug">
              {{ item.node.description || t('creatorSceneEmptyDesc') }}
            </p>
          </button>
        </div>
      </div>

      <!-- Compact Card List Mode -->
      <div v-else class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-2">
        <button
          v-for="n in nodes"
          :key="n.id"
          type="button"
          class="rounded-xl border p-3 text-left space-y-1 cursor-pointer transition-colors"
          :class="selectedNodeId === n.id
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/30'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 hover:border-[var(--accent-border)]'"
          @click="selectedNodeId = n.id"
        >
          <div class="flex items-center justify-between gap-1.5">
            <span class="font-semibold text-[var(--text-primary)] truncate">{{ n.name || n.id }}</span>
            <span class="px-1.5 py-0.5 rounded text-[9.5px] uppercase" :class="typeBadgeClass(n.type)">{{ n.type }}</span>
          </div>
          <p class="text-[11px] text-[var(--text-muted)] line-clamp-2">{{ n.description || t('creatorSceneEmptyDesc') }}</p>
        </button>
      </div>

      <!-- Selected Node Inspector -->
      <section v-if="selectedNode" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-4 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <strong class="text-[var(--text-primary)]">{{ selectedNode.name || selectedNode.id }}</strong>
            <span class="font-mono text-[10.5px] text-[var(--text-muted)]">{{ selectedNode.id }}</span>
          </div>
          <div class="flex items-center gap-1.5">
            <DfButton
              size="xs"
              :variant="startIds.includes(selectedNode.id) ? 'accent-soft' : 'outline'"
              @click="toggleStart(selectedNode.id)"
            >
              <Star class="h-3 w-3" />
              <span>{{ t('creatorSceneStartNode') }}</span>
            </DfButton>
            <DfButton size="xs" variant="ghost" :title="t('delete')" :aria-label="t('delete')" @click="removeSelectedNode">
              <Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" />
            </DfButton>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <DfField for-id="creator-node-name" :label="t('creatorSchemaFieldName')" class="space-y-1 sm:col-span-2">
            <template #default="{ id }">
              <DfInput :id="id" :model-value="selectedNode.name" @update:model-value="updateSelectedField('name', String($event))" />
            </template>
          </DfField>
          <DfField for-id="creator-node-type" :label="t('creatorSchemaFieldType')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="sm"
                class="pl-2.5 text-xs"
                :model-value="selectedNode.type"
                @update:model-value="updateSelectedField('type', String($event))"
              >
                <option value="scene">scene</option>
                <option value="encounter">encounter</option>
                <option value="npc">npc</option>
              </DfSelect>
            </template>
          </DfField>
        </div>

        <DfField for-id="creator-node-description" :label="t('description')" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea
              :id="id"
              :model-value="selectedNode.description"
              :rows="3"
              class="p-2.5 text-xs"
              @update:model-value="updateSelectedField('description', String($event))"
            />
          </template>
        </DfField>

        <!-- Transitions / Branch Links -->
        <div class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
          <div class="flex items-center gap-1.5 font-medium text-[var(--text-secondary)]">
            <Link2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('creatorSceneTransitions') }}</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="candidate in nodes.filter(n => n.id !== selectedNode!.id)"
              :key="candidate.id"
              type="button"
              class="px-2.5 py-1 rounded-lg border text-[11px] cursor-pointer transition-colors"
              :class="selectedNode.transitions.some(tr => tr.to === candidate.id)
                ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
              @click="toggleTransition(candidate.id)"
            >
              {{ candidate.name || candidate.id }}
            </button>
          </div>
          <div v-if="selectedNode.transitions.length" class="space-y-1.5">
            <div
              v-for="tr in selectedNode.transitions"
              :key="tr.to"
              class="flex flex-col sm:flex-row sm:items-center gap-1.5 sm:gap-2"
            >
              <span class="font-mono text-[11px] text-[var(--text-muted)] shrink-0 truncate max-w-full">→ {{ tr.to }}</span>
              <DfInput
                :model-value="tr.label || tr.condition || ''"
                :placeholder="t('creatorSceneTransitionConditionPlaceholder')"
                class="flex-1"
                @update:model-value="updateTransitionLabel(tr.to, String($event))"
              />
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
