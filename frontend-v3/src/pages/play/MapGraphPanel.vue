<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Compass, LocateFixed, Navigation, Search } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

interface MapLocationNode {
  id: string
  name: string
  description: string
  connected_to: string[]
  isCurrent: boolean
  x: number
  y: number
}

const props = withDefaults(defineProps<{
  gameKey: string
  currentScene?: string
  compact?: boolean
}>(), { currentScene: '', compact: false })

const emit = defineEmits<{
  traveled: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const loading = ref(false)
const rawMap = ref<Record<string, unknown> | null>(null)
const search = ref('')
const selectedId = ref('')
const traveling = ref(false)

// Pan & zoom state
const zoom = ref(1)
const pan = ref({ x: 0, y: 0 })
let dragging = false
let dragStart = { x: 0, y: 0, px: 0, py: 0 }

async function loadMap() {
  if (!props.gameKey) return
  loading.value = true
  try {
    rawMap.value = await gamesApi.map(props.gameKey)
  } catch {
    rawMap.value = null
  } finally {
    loading.value = false
  }
}

const nodes = computed<MapLocationNode[]>(() => {
  const m = rawMap.value
  if (!m) return []
  const current = String(m.current_scene || props.currentScene || '').toLowerCase()
  const rawLocs = Array.isArray(m.locations)
    ? m.locations
    : m.locations && typeof m.locations === 'object'
      ? Object.entries(m.locations as Record<string, unknown>).map(([k, v]) => ({
          id: k,
          ...(typeof v === 'object' && v ? (v as Record<string, unknown>) : { name: String(v) }),
        }))
      : []

  const list = rawLocs.map((item, idx) => {
    const rec = (typeof item === 'object' && item ? item : { name: String(item) }) as Record<string, unknown>
    const name = String(rec.name || rec.title || rec.id || `Location ${idx + 1}`)
    const id = String(rec.id || name)
    const connectedRaw = rec.connected_to || rec.connections || rec.neighbors || []
    const connected_to = Array.isArray(connectedRaw) ? connectedRaw.map(c => String(c)) : []
    const isCurrent = Boolean(rec.is_current || rec.current) ||
      (current !== '' && (name.toLowerCase() === current || id.toLowerCase() === current || current.includes(name.toLowerCase())))
    return {
      id,
      name,
      description: String(rec.description || rec.summary || rec.notes || ''),
      connected_to,
      isCurrent,
      rawX: typeof rec.x === 'number' ? rec.x : null,
      rawY: typeof rec.y === 'number' ? rec.y : null,
    }
  })

  // Deterministic radial / banded layout when backend doesn't supply coordinates
  const count = Math.max(1, list.length)
  const radius = Math.min(220, 95 + count * 14)
  return list.map((n, i) => {
    const angle = (i / count) * Math.PI * 2 - Math.PI / 2
    const x = n.rawX !== null ? n.rawX : Math.round(320 + Math.cos(angle) * (n.isCurrent ? radius * 0.25 : radius))
    const y = n.rawY !== null ? n.rawY : Math.round(210 + Math.sin(angle) * (n.isCurrent ? radius * 0.25 : radius * 0.72))
    return {
      id: n.id,
      name: n.name,
      description: n.description,
      connected_to: n.connected_to,
      isCurrent: n.isCurrent,
      x,
      y,
    }
  })
})

const filteredIds = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return new Set(nodes.value.map(n => n.id))
  return new Set(nodes.value.filter(n => n.name.toLowerCase().includes(q) || n.description.toLowerCase().includes(q)).map(n => n.id))
})

const edges = computed(() => {
  const mapById = new Map<string, MapLocationNode>()
  const mapByName = new Map<string, MapLocationNode>()
  for (const n of nodes.value) {
    mapById.set(n.id, n)
    mapByName.set(n.name.toLowerCase(), n)
  }
  const seen = new Set<string>()
  const out: Array<{ key: string; from: MapLocationNode; to: MapLocationNode }> = []

  const addPair = (a?: MapLocationNode, b?: MapLocationNode) => {
    if (!a || !b || a.id === b.id) return
    const key = [a.id, b.id].sort().join('::')
    if (seen.has(key)) return
    seen.add(key)
    out.push({ key, from: a, to: b })
  }

  for (const n of nodes.value) {
    for (const target of n.connected_to) {
      addPair(n, mapById.get(target) || mapByName.get(target.toLowerCase()))
    }
  }
  const rawEdges = rawMap.value?.edges
  if (Array.isArray(rawEdges)) {
    for (const e of rawEdges) {
      const rec = e as Record<string, unknown>
      const a = mapById.get(String(rec.from || rec.source || '')) || mapByName.get(String(rec.from || rec.source || '').toLowerCase())
      const b = mapById.get(String(rec.to || rec.target || '')) || mapByName.get(String(rec.to || rec.target || '').toLowerCase())
      addPair(a, b)
    }
  }
  return out
})

const selectedNode = computed<MapLocationNode | null>(() => {
  if (!nodes.value.length) return null
  return nodes.value.find(n => n.id === selectedId.value)
    || nodes.value.find(n => n.isCurrent)
    || nodes.value[0]
})

function recenter() {
  zoom.value = 1
  pan.value = { x: 0, y: 0 }
}

function onWheel(e: WheelEvent) {
  e.preventDefault()
  const delta = e.deltaY > 0 ? -0.1 : 0.1
  zoom.value = Math.max(0.55, Math.min(2.2, Number((zoom.value + delta).toFixed(2))))
}

function onPointerDown(e: PointerEvent) {
  dragging = true
  dragStart = { x: e.clientX, y: e.clientY, px: pan.value.x, py: pan.value.y }
}

function onPointerMove(e: PointerEvent) {
  if (!dragging) return
  pan.value = {
    x: dragStart.px + (e.clientX - dragStart.x),
    y: dragStart.py + (e.clientY - dragStart.y),
  }
}

function onPointerUp() {
  dragging = false
}

async function travelTo(targetName: string) {
  if (!props.gameKey || !targetName) return
  traveling.value = true
  try {
    await gamesApi.travelRequest(props.gameKey, targetName)
    toast.success(t('travelToHere'))
    emit('traveled')
    await loadMap()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    traveling.value = false
  }
}

watch(() => props.gameKey, () => { void loadMap() })
onMounted(() => { void loadMap() })
</script>

<template>
  <div class="space-y-3">
    <div class="flex items-center gap-2">
      <div class="relative flex-1">
        <Search class="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-[var(--text-muted)]" />
        <input
          v-model="search"
          type="text"
          :placeholder="t('locationSearchPlaceholder')"
          class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        />
      </div>
      <DfButton size="xs" variant="outline" :title="t('recenterMap')" @click="recenter">
        <LocateFixed class="h-3.5 w-3.5" />
      </DfButton>
    </div>

    <div
      v-if="nodes.length"
      class="relative rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/85 overflow-hidden select-none cursor-grab active:cursor-grabbing"
      :class="compact ? 'h-[230px]' : 'h-[440px]'"
      @wheel="onWheel"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointerleave="onPointerUp"
    >
      <svg viewBox="0 0 640 420" class="w-full h-full">
        <g :transform="`translate(${pan.x} ${pan.y}) scale(${zoom})`">
          <line
            v-for="edge in edges"
            :key="edge.key"
            :x1="edge.from.x"
            :y1="edge.from.y"
            :x2="edge.to.x"
            :y2="edge.to.y"
            stroke="var(--accent-border)"
            stroke-opacity="0.55"
            stroke-width="2"
            stroke-dasharray="4 3"
          />

          <g
            v-for="node in nodes"
            :key="node.id"
            class="cursor-pointer"
            :opacity="filteredIds.has(node.id) ? 1 : 0.22"
            @click.stop="selectedId = node.id"
          >
            <circle
              v-if="node.isCurrent"
              :cx="node.x"
              :cy="node.y"
              r="20"
              fill="var(--accent-soft)"
              stroke="var(--accent-strong)"
              stroke-width="1.5"
              stroke-dasharray="3 3"
            />
            <circle
              :cx="node.x"
              :cy="node.y"
              :r="selectedNode?.id === node.id ? 13 : 10"
              :fill="node.isCurrent ? 'var(--accent-strong)' : selectedNode?.id === node.id ? 'var(--accent)' : 'var(--bg-surface-2)'"
              :stroke="selectedNode?.id === node.id || node.isCurrent ? 'var(--accent-strong)' : 'var(--border-default)'"
              stroke-width="2"
            />
            <text
              :x="node.x"
              :y="node.y + 24"
              text-anchor="middle"
              fill="var(--text-primary)"
              font-size="11"
              font-weight="600"
            >
              {{ node.name.length > 14 ? `${node.name.slice(0, 14)}…` : node.name }}
            </text>
          </g>
        </g>
      </svg>
    </div>

    <div
      v-else
      class="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 px-4 py-8 text-center space-y-1.5"
    >
      <Compass class="h-5 w-5 mx-auto text-[var(--text-muted)]" />
      <p class="text-xs text-[var(--text-muted)]">{{ loading ? t('loading') : t('locationGraphEmpty') }}</p>
    </div>

    <!-- Selected Location Detail Card -->
    <article
      v-if="selectedNode"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2"
    >
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0">
          <div class="flex items-center gap-1.5">
            <strong class="text-xs font-bold text-[var(--text-primary)] truncate">{{ selectedNode.name }}</strong>
            <span
              v-if="selectedNode.isCurrent"
              class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10px] font-semibold text-[var(--accent-strong)] shrink-0"
            >
              {{ t('currentLocationTag') }}
            </span>
          </div>
          <p v-if="selectedNode.description" class="text-[11.5px] text-[var(--text-muted)] mt-1 leading-relaxed">
            {{ selectedNode.description }}
          </p>
        </div>
        <DfButton
          v-if="!selectedNode.isCurrent"
          size="xs"
          variant="primary"
          :loading="traveling"
          @click="travelTo(selectedNode.name)"
        >
          <Navigation class="h-3 w-3" />
          <span>{{ t('travelToHere') }}</span>
        </DfButton>
      </div>

      <div v-if="selectedNode.connected_to.length" class="space-y-1 pt-1 border-t border-[var(--border-subtle)]">
        <span class="text-[10.5px] text-[var(--text-muted)]">{{ t('connectedLocations') }}</span>
        <div class="flex flex-wrap gap-1">
          <button
            v-for="target in selectedNode.connected_to"
            :key="target"
            type="button"
            class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer"
            @click="selectedId = nodes.find(n => n.id === target || n.name === target)?.id || selectedId"
          >
            {{ target }}
          </button>
        </div>
      </div>
    </article>
  </div>
</template>
