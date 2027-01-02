<script setup lang="ts">
import { computed } from 'vue'
import { BookOpen, ScrollText } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import { useActorDossier } from '@/composables/useActorDossier'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import {
  actorTemplateRef,
  encounterResolution,
  hasStatBlockText,
  liveActorValues,
  statBlockFor,
  type CombatEnemyInstance,
} from './combatActorContext'

const props = withDefaults(defineProps<{
  gameplayRes: JsonRecord | null
  isGm?: boolean
  selectedActorId?: string
  gameKey?: string
  runId?: string
  graphProjection?: Record<string, unknown> | null
  focusedNodeId?: string
}>(), {
  isGm: false,
  selectedActorId: '',
  gameKey: '',
  runId: '',
  graphProjection: null,
  focusedNodeId: '',
})

const { t } = useAppLocale()
const dossier = useActorDossier()

const combat = computed<JsonRecord>(() => {
  const gameplay = props.gameplayRes?.gameplay
  const row = gameplay && typeof gameplay === 'object' ? gameplay as JsonRecord : props.gameplayRes || {}
  const c = row.combat
  return c && typeof c === 'object' ? c as JsonRecord : {}
})
const actors = computed<Array<Record<string, unknown>>>(() =>
  Array.isArray(combat.value.actors)
    ? combat.value.actors.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    : [],
)
const selectedActor = computed(() =>
  actors.value.find(item => String(item.actor_id || '') === props.selectedActorId) || null,
)
const enemies = computed<CombatEnemyInstance[]>(() =>
  Array.isArray(combat.value.enemies) ? combat.value.enemies as CombatEnemyInstance[] : [],
)
const templateRef = computed(() => actorTemplateRef(props.selectedActorId, enemies.value))
const statBlock = computed(() => statBlockFor(combat.value.stat_blocks, props.selectedActorId))
const live = computed(() => liveActorValues(selectedActor.value))
const resolution = computed(() => encounterResolution(props.graphProjection, props.focusedNodeId))

function openDossier() {
  if (!templateRef.value || !props.gameKey || !props.runId) return
  void dossier.openActor(props.gameKey, props.runId, templateRef.value)
}

function textRows(rows: unknown[]): string[] {
  return rows.map(item => typeof item === 'string' ? item : JSON.stringify(item))
}
</script>

<template>
  <section
    v-if="isGm"
    class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2.5 text-xs"
    data-testid="combat-encounter-context"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h4 class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] inline-flex items-center gap-1.5">
        <ScrollText class="h-3.5 w-3.5" />{{ t('combatContextTitle') }}
      </h4>
      <DfButton v-if="templateRef" size="xs" variant="outline" @click="openDossier">
        <BookOpen class="h-3.5 w-3.5" />
        <span>{{ t('combatContextOpenDossier') }}</span>
      </DfButton>
    </div>

    <div v-if="selectedActor" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5 space-y-1.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="font-semibold text-[var(--text-primary)]">{{ selectedActor.name }}</span>
        <span class="font-mono text-[11px] text-[var(--text-secondary)]">
          {{ t('combatContextLive', { hp: live.hp, maxHp: live.max_hp, ac: live.armor_class ?? '-' }) }}
        </span>
      </div>
      <p v-if="live.conditions.length" class="text-[11px] text-[var(--text-secondary)]">
        {{ t('combatContextConditions', { list: live.conditions.join(', ') }) }}
      </p>
      <p v-if="!templateRef" class="text-[11px] text-[var(--text-muted)]">{{ t('combatContextNoBinding') }}</p>
      <div v-if="hasStatBlockText(statBlock)" class="space-y-1.5 pt-1">
        <div v-for="group in [
          { key: 'traits', label: t('combatContextTraits') },
          { key: 'attacks', label: t('combatContextAttacks') },
          { key: 'actions', label: t('combatContextActions') },
          { key: 'reactions', label: t('combatContextReactions') },
        ]" :key="group.key" class="space-y-1">
          <p class="text-[11px] font-semibold text-[var(--text-muted)]">{{ group.label }}</p>
          <p v-for="(line, i) in textRows(statBlock[group.key as 'traits' | 'attacks' | 'actions' | 'reactions'])" :key="i"
            class="whitespace-pre-wrap text-[var(--text-primary)]">{{ line }}</p>
        </div>
      </div>
      <p v-else class="text-[11px] text-[var(--text-secondary)]">{{ t('combatContextNoStatBlock') }}</p>
    </div>
    <p v-else class="text-[var(--text-muted)]">{{ t('combatContextNoSelection') }}</p>

    <div v-if="resolution" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5 space-y-1.5">
      <div class="flex flex-wrap items-center justify-between gap-1.5">
        <span class="font-semibold text-[var(--text-primary)]">{{ resolution.name }}</span>
        <DfBadge v-if="resolution.resolution_types.length" size="sm" variant="info">
          {{ resolution.resolution_types.join(', ') }}
        </DfBadge>
      </div>
      <p v-if="resolution.gm_notes" class="whitespace-pre-wrap text-[var(--text-secondary)]">{{ resolution.gm_notes }}</p>
      <div v-if="resolution.source_refs.length" class="flex flex-wrap gap-1">
        <DfBadge v-for="ref in resolution.source_refs" :key="ref" size="sm" variant="neutral">{{ ref }}</DfBadge>
      </div>
    </div>
  </section>
</template>
