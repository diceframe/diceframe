<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Link2, Unlink, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { ApiError, errorMessage } from '@/api/client'
import { catalogApi } from '@/api/modules/catalog'
import { gamesApi } from '@/api/modules/games'
import { useAppLocale } from '@/lib/i18n'
import { diceframeActorRef, mergeTokenPatch, type TokenBindKind } from './tacticalDocument'

export interface TokenBindTarget {
  kind: TokenBindKind
  id: string
  label: string
}

const props = defineProps<{
  open: boolean
  gameKey: string
  sceneId: string
  token: Record<string, unknown> | null
  revision?: number
}>()

const emit = defineEmits<{
  close: []
  bound: [revision?: number]
}>()

const { t } = useAppLocale()

const targets = ref<TokenBindTarget[]>([])
const loading = ref(false)
const loadError = ref('')
const saving = ref(false)
const saveError = ref('')
const conflict = ref(false)
const selectedKey = ref('')
const workingToken = ref<Record<string, unknown> | null>(null)
const workingRevision = ref<number | undefined>(undefined)

const BIND_KINDS = new Set<string>(['player', 'enemy', 'companion'])

const currentActorRef = computed(() => {
  const refObj = workingToken.value?.actor_ref
  return refObj && typeof refObj === 'object' ? (refObj as Record<string, unknown>) : null
})

const hasBinding = computed(() => Boolean(currentActorRef.value))

const groups = computed(() => {
  const defs: Array<{ kind: TokenBindKind; label: string }> = [
    { kind: 'player', label: t('tacticalBindGroupPlayers') },
    { kind: 'enemy', label: t('tacticalBindGroupEnemies') },
    { kind: 'companion', label: t('tacticalBindGroupCompanions') },
  ]
  return defs
    .map(g => ({ ...g, items: targets.value.filter(item => item.kind === g.kind) }))
    .filter(g => g.items.length > 0)
})

const selectedTarget = computed(() =>
  targets.value.find(item => `${item.kind}:${item.id}` === selectedKey.value) || null,
)

async function loadTargets() {
  if (!props.gameKey) return
  loading.value = true
  loadError.value = ''
  const merged = new Map<string, TokenBindTarget>()
  const add = (kind: TokenBindKind, id: string, label: string) => {
    if (!id) return
    const k = `${kind}:${id}`
    if (!merged.has(k)) merged.set(k, { kind, id, label: label || id })
  }
  try {
    const [chars, actions] = await Promise.all([
      gamesApi.characters(props.gameKey),
      gamesApi.availableActions(props.gameKey).catch(() => null),
    ])
    for (const p of chars.players || []) {
      if (p?.user_id) add('player', p.user_id, p.character_name || p.user_id)
    }
    for (const comp of chars.companions || []) {
      const id = String(comp?.id || comp?.name || '')
      const name = String(comp?.name || id)
      if (id) add('companion', id, name)
    }
    for (const npc of chars.npcs || []) {
      const id = String(npc.id || npc.npc_id || npc.name || '')
      const name = String(npc.name || id)
      if (id) add('companion', id, name)
    }
    const rawActions = (actions || {}) as Record<string, unknown>
    const gameplay = (rawActions.gameplay || rawActions) as Record<string, unknown>
    const presets = Array.isArray(gameplay.encounter_presets) ? gameplay.encounter_presets : []
    for (const preset of presets) {
      const enemies = Array.isArray((preset as Record<string, unknown>).enemies)
        ? ((preset as Record<string, unknown>).enemies as Array<Record<string, unknown>>)
        : []
      for (const enemy of enemies) {
        const id = typeof enemy.id === 'string' ? enemy.id : ''
        const name = typeof enemy.name === 'string' ? enemy.name : id
        if (id) add('enemy', id, name)
      }
    }
    const combat = gameplay.combat as Record<string, unknown> | undefined
    const actors = Array.isArray(combat?.actors) ? (combat.actors as Array<Record<string, unknown>>) : []
    for (const actor of actors) {
      const actorId = typeof actor.actor_id === 'string' ? actor.actor_id : ''
      const idx = actorId.indexOf(':')
      if (idx <= 0) continue
      const kind = actorId.slice(0, idx)
      const id = actorId.slice(idx + 1)
      if (BIND_KINDS.has(kind) && id) {
        add(kind as TokenBindKind, id, typeof actor.name === 'string' ? actor.name : id)
      }
    }
    targets.value = [...merged.values()]
  } catch (cause) {
    loadError.value = errorMessage(cause)
    targets.value = []
  } finally {
    loading.value = false
  }
}

async function writeBinding(actorRef: Record<string, unknown> | null) {
  if (!props.gameKey || !props.sceneId || !workingToken.value || saving.value) return
  saving.value = true
  saveError.value = ''
  conflict.value = false
  try {
    const tokenId = String(workingToken.value.canonical_id || '')
    const fullDoc = mergeTokenPatch(workingToken.value, { actor_ref: actorRef })
    const res = await catalogApi.updateTacticalToken(
      props.gameKey,
      props.sceneId,
      tokenId,
      fullDoc,
      workingRevision.value,
    )
    workingRevision.value = res.revision ?? workingRevision.value
    workingToken.value = fullDoc
    selectedKey.value = ''
    emit('bound', res.revision)
    emit('close')
  } catch (cause) {
    if (
      cause instanceof ApiError
      && (cause.code === 'tactical_scene_stale_revision' || cause.code === 'tactical_scene_invalid_payload')
    ) {
      conflict.value = true
    }
    saveError.value = errorMessage(cause)
  } finally {
    saving.value = false
  }
}

async function reloadToken() {
  if (!props.gameKey || !props.sceneId || !workingToken.value) return
  try {
    const detail = await catalogApi.tacticalSceneDetail(props.gameKey, props.sceneId)
    const tokenId = String(workingToken.value.canonical_id || '')
    const fresh = detail.scene?.placeables?.tokens?.[tokenId] as unknown as Record<string, unknown> | undefined
    if (fresh) workingToken.value = fresh
    workingRevision.value = detail.revision
    conflict.value = false
    saveError.value = ''
  } catch (cause) {
    saveError.value = errorMessage(cause)
  }
}

watch(
  () => [props.open, props.token, props.revision] as const,
  ([isOpen, tok, rev]) => {
    if (!isOpen) return
    workingToken.value = tok ? { ...tok } : null
    workingRevision.value = rev
    selectedKey.value = ''
    saveError.value = ''
    conflict.value = false
    void loadTargets()
  },
  { immediate: true },
)
</script>

<template>
  <DfModal :open="open" :title="t('tacticalActorBind')" width="max-w-lg" @close="emit('close')">
    <div class="space-y-3.5 text-xs">
      <div v-if="workingToken" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 flex flex-wrap items-center justify-between gap-2">
        <div class="space-y-0.5">
          <strong class="text-[13px] text-[var(--text-primary)]">
            {{ (workingToken.display as Record<string, unknown> | undefined)?.name || workingToken.name || workingToken.canonical_id }}
          </strong>
          <p class="text-[11px] text-[var(--text-muted)]">
            <span v-if="currentActorRef">{{ currentActorRef.kind }}:{{ currentActorRef.id }}</span>
            <span v-else>{{ t('tacticalActorUnbound') }}</span>
          </p>
        </div>
        <DfButton v-if="hasBinding" size="xs" variant="outline" :loading="saving" @click="writeBinding(null)">
          <Unlink class="h-3.5 w-3.5" />
          <span>{{ t('tacticalActorUnbind') }}</span>
        </DfButton>
      </div>

      <div v-if="conflict" data-testid="token-bind-reload-banner" class="flex items-center justify-between gap-2 rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 text-[var(--warning)]">
        <span>{{ saveError || t('tacticalImportStaleHint') }}</span>
        <DfButton size="xs" variant="outline" data-testid="token-bind-reload-btn" @click="reloadToken">{{ t('retry') }}</DfButton>
      </div>
      <p v-else-if="saveError" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[var(--danger)]">{{ saveError }}</p>

      <p v-if="loading" class="py-6 text-center text-[var(--text-muted)]">{{ t('loading') }}</p>
      <p v-else-if="loadError" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[var(--danger)]">{{ loadError }}</p>
      <div v-else-if="!groups.length" class="py-8 text-center text-[var(--text-muted)] space-y-1.5">
        <Users class="h-6 w-6 mx-auto opacity-55" />
        <p>{{ t('tacticalBindNoTargets') }}</p>
      </div>

      <div v-else class="space-y-3 max-h-[42vh] overflow-y-auto pr-1">
        <fieldset
          v-for="group in groups"
          :key="group.kind"
          class="rounded-xl border border-[var(--border-subtle)] p-2.5 space-y-1.5"
        >
          <legend class="px-1.5 font-semibold text-[var(--text-secondary)]">{{ group.label }}</legend>
          <label
            v-for="target in group.items"
            :key="`${target.kind}:${target.id}`"
            class="flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 cursor-pointer transition-colors"
            :class="selectedKey === `${target.kind}:${target.id}`
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/50'
              : 'border-transparent hover:bg-[var(--bg-surface-2)]'"
          >
            <span class="inline-flex items-center gap-2 min-w-0">
              <input
                v-model="selectedKey"
                type="radio"
                name="tactical-bind-target"
                :value="`${target.kind}:${target.id}`"
                class="accent-[var(--accent)]"
              />
              <span class="font-medium text-[var(--text-primary)] truncate">{{ target.label }}</span>
            </span>
            <code class="text-[10.5px] font-mono text-[var(--text-muted)] shrink-0">{{ target.id }}</code>
          </label>
        </fieldset>
      </div>
    </div>

    <template #footer>
      <DfButton variant="ghost" :disabled="saving" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton
        variant="primary"
        :loading="saving"
        :disabled="!selectedTarget"
        @click="selectedTarget && writeBinding(diceframeActorRef(gameKey, selectedTarget.kind, selectedTarget.id) as unknown as Record<string, unknown>)"
      >
        <Link2 class="h-3.5 w-3.5" />
        <span>{{ t('tacticalBindSubmit') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
