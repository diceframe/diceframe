<script setup lang="ts">
import { computed, ref } from 'vue'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfDrawer from '@/components/ui/DfDrawer.vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import { useAppLocale } from '@/lib/i18n'
import { useActorDossier } from '@/composables/useActorDossier'
import { resolveRulesetUi } from '@/features/rulesets/uiRegistry'

const props = withDefaults(defineProps<{
  gameKey: string
  runId: string
  runtimeId?: string
  ruleId?: string
}>(), {
  runtimeId: '',
  ruleId: '',
})

const { t } = useAppLocale()
const dossier = useActorDossier()
const activeTab = ref('roleplay')
const tabs: DfTabItem[] = [
  { id: 'roleplay', label: t('actorDossierTabRoleplay') },
  { id: 'mechanics', label: t('actorDossierTabMechanics') },
  { id: 'run', label: t('actorDossierTabRun') },
  { id: 'source', label: t('actorDossierTabSource') },
]

const mechanicsPanel = computed(() =>
  resolveRulesetUi(props.runtimeId, props.ruleId)?.actorDossierPanel || null,
)
const payload = computed(() => dossier.dossier.value)
const roleplay = computed(() => payload.value?.roleplay || null)
const mechanics = computed(() => payload.value?.mechanics || null)
const runState = computed(() => payload.value?.run || {})
const sourceState = computed(() => payload.value?.source || null)

function entries(rows: Array<Record<string, unknown>> | undefined) {
  return (rows || []).map((row, index) => ({
    key: `${String(row.ref || '')}-${index}`,
    ref: String(row.ref || ''),
    name: String(row.name || row.ref || ''),
    role: String(row.role || ''),
    usage_hint: String(row.usage_hint || ''),
    section_path: Array.isArray(row.section_path) ? row.section_path.map(String).join(' / ') : '',
    text: String(row.text || ''),
    provenance: row.provenance && typeof row.provenance === 'object'
      ? (row.provenance as Record<string, unknown>)
      : null,
  }))
}

function listOf(value: unknown): string[] {
  return Array.isArray(value) ? value.map(String) : []
}
</script>

<template>
  <DfDrawer
    :open="dossier.isOpen.value"
    :title="payload?.name || t('actorDossierTitle')"
    :subtitle="dossier.activeRef.value"
    @close="dossier.close()"
  >
    <div class="space-y-3 text-xs">
      <DfAlert v-if="dossier.error.value" variant="danger">{{ dossier.error.value }}</DfAlert>
      <p v-else-if="dossier.loading.value" class="text-[var(--text-secondary)]">{{ t('actorDossierLoading') }}</p>
      <template v-else-if="payload">
        <p v-if="payload.permissions?.player_has_secret_access === false" class="text-[var(--text-muted)]">
          {{ t('actorDossierGmOnly') }}
        </p>
        <DfTabs v-model="activeTab" :items="tabs" size="sm" />

        <div v-if="activeTab === 'roleplay'" class="space-y-3">
          <DfAlert v-if="!roleplay?.actor_view_declared" variant="warning">
            {{ t('actorDossierLegacyFailClosed') }}
          </DfAlert>
          <section v-for="group in [
            { key: 'truth', label: t('actorDossierTruth') },
            { key: 'knowledge', label: t('actorDossierKnowledge') },
            { key: 'dialogue', label: t('actorDossierDialogue') },
          ]" :key="group.key" class="space-y-1.5">
            <h4 class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ group.label }}</h4>
            <div v-for="item in entries(roleplay?.[group.key as 'truth' | 'knowledge' | 'dialogue'])" :key="item.key"
              class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-1.5">
              <div class="flex flex-wrap items-center justify-between gap-1.5">
                <span class="font-semibold text-[var(--text-primary)]">{{ item.name }}</span>
                <DfBadge v-if="item.role" size="sm" variant="info">{{ item.role }}</DfBadge>
              </div>
              <p class="font-mono text-[11px] text-[var(--text-muted)]">{{ item.ref }} · {{ item.section_path }}</p>
              <p class="whitespace-pre-wrap text-[var(--text-primary)]">{{ item.text || t('actorDossierEmptyBlock') }}</p>
              <p v-if="item.usage_hint" class="text-[var(--text-secondary)]">{{ item.usage_hint }}</p>
            </div>
            <p v-if="!entries(roleplay?.[group.key as 'truth' | 'knowledge' | 'dialogue']).length" class="text-[var(--text-secondary)]">
              {{ t('actorDossierEmptyGroup') }}
            </p>
          </section>

          <section class="space-y-1.5">
            <h4 class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('actorDossierExposure') }}</h4>
            <p v-for="item in (roleplay?.exposure || [])" :key="String(item.ref)" class="font-mono text-[11px] text-[var(--text-secondary)]">
              {{ item.ref }}<span v-if="item.usage_hint"> — {{ item.usage_hint }}</span>
            </p>
            <p v-if="!(roleplay?.exposure || []).length" class="text-[var(--text-secondary)]">{{ t('actorDossierEmptyGroup') }}</p>
          </section>
        </div>

        <div v-else-if="activeTab === 'mechanics'">
          <component
            :is="mechanicsPanel"
            v-if="mechanicsPanel"
            :statblock="mechanics?.statblock || null"
            :available="Boolean(mechanics?.available)"
          />
          <p v-else class="text-[var(--text-secondary)]">{{ t('actorDossierNoStatblock') }}</p>
          <p class="pt-2 text-[11px] text-[var(--text-muted)]">{{ t('actorDossierTemplateOnly') }}</p>
        </div>

        <div v-else-if="activeTab === 'run'" class="space-y-2">
          <div v-for="row in [
            { label: t('actorDossierKnownRefs'), values: listOf(runState.known_refs) },
            { label: t('actorDossierRevealed'), values: listOf(runState.revealed) },
            { label: t('actorDossierActiveNodes'), values: listOf(runState.active_nodes) },
            { label: t('actorDossierClosedNodes'), values: listOf(runState.closed_nodes) },
          ]" :key="row.label" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5">
            <p class="font-semibold text-[var(--text-primary)]">{{ row.label }}</p>
            <p v-if="!row.values.length" class="text-[var(--text-muted)]">{{ t('actorDossierEmptyGroup') }}</p>
            <p v-for="value in row.values" :key="value" class="font-mono text-[11px] text-[var(--text-secondary)]">{{ value }}</p>
          </div>
          <p class="text-[var(--text-secondary)]">
            {{ t('actorDossierFocusAnchor', { focus: String(runState.focused_node_id || '-'), anchor: String(runState.scene_anchor || '-') }) }}
          </p>
        </div>

        <div v-else class="space-y-2">
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1">
            <p class="font-semibold text-[var(--text-primary)]">{{ t('actorDossierSourceRefs') }}</p>
            <p v-for="item in (sourceState?.source_refs || [])" :key="String(item.ref)" class="font-mono text-[11px] text-[var(--text-secondary)]">
              {{ item.ref }} · {{ item.role }}
            </p>
            <p v-if="!(sourceState?.source_refs || []).length" class="text-[var(--text-muted)]">{{ t('actorDossierEmptyGroup') }}</p>
          </div>
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1">
            <p class="font-semibold text-[var(--text-primary)]">{{ t('actorDossierEvidence') }}</p>
            <p v-for="(item, index) in (sourceState?.provenance || [])" :key="index" class="font-mono text-[11px] text-[var(--text-secondary)]">
              {{ item.ref }} · {{ JSON.stringify(item.provenance || item.evidence || {}) }}
            </p>
            <p v-if="!(sourceState?.provenance || []).length" class="text-[var(--text-muted)]">{{ t('actorDossierEmptyGroup') }}</p>
          </div>
          <div v-if="(sourceState?.see_also_refs || []).length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5">
            <p class="font-semibold text-[var(--text-primary)]">{{ t('actorDossierSeeAlso') }}</p>
            <p v-for="ref in (sourceState?.see_also_refs || [])" :key="ref" class="font-mono text-[11px] text-[var(--text-secondary)]">{{ ref }}</p>
          </div>
        </div>
      </template>
    </div>
  </DfDrawer>
</template>
