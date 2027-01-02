<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CheckCircle2, Eye, Save } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect, { type DfSelectOption } from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'
import type { WorkbenchSourceAuthoringDescriptor } from './api'
import {
  actorViewOptions,
  actorViewWarnings,
  batchDiffStatusKey,
  batchNodeOptions,
  selectBatchNodeIds,
  type ActorViewOption,
} from './sourceAuthoringModel'
import { useSourceAuthoring } from './sourceAuthoringContext'

const props = defineProps<{
  plan: Record<string, unknown>
  descriptor: WorkbenchSourceAuthoringDescriptor | null
  disabled: boolean
}>()

const { t } = useAppLocale()
const authoring = useSourceAuthoring()
const filterMode = ref<'all' | 'chapter' | 'objective' | 'milestone'>('all')
const filterValue = ref('')
const included = ref<Record<string, boolean>>({})

const options = computed(() => batchNodeOptions(props.plan))
const chapters = computed<DfSelectOption[]>(() => Array.from(new Set(options.value.map(o => o.chapter_id).filter(Boolean)))
  .map(id => ({ value: id, label: id })))
const objectives = computed<DfSelectOption[]>(() => {
  const adventure = props.plan.adventure
  if (!adventure || typeof adventure !== 'object' || Array.isArray(adventure)) return []
  const rows = (adventure as Record<string, unknown>).objectives
  return Array.isArray(rows)
    ? rows.filter(row => row && typeof row === 'object' && typeof (row as Record<string, unknown>).id === 'string')
      .map(row => {
        const item = row as Record<string, unknown>
        return { value: String(item.id), label: String(item.name || item.id) }
      })
    : []
})
const milestones = computed<DfSelectOption[]>(() => {
  const adventure = props.plan.adventure
  if (!adventure || typeof adventure !== 'object' || Array.isArray(adventure)) return []
  const rows = (adventure as Record<string, unknown>).milestones
  return Array.isArray(rows)
    ? rows.filter(row => row && typeof row === 'object' && typeof (row as Record<string, unknown>).id === 'string')
      .map(row => {
        const item = row as Record<string, unknown>
        return { value: String(item.id), label: String(item.name || item.id) }
      })
    : []
})

const filteredOptions = computed(() => {
  const all = options.value
  if (filterMode.value === 'chapter' && filterValue.value) return all.filter(o => o.chapter_id === filterValue.value)
  if (filterMode.value === 'objective' || filterMode.value === 'milestone') {
    const ids = selectBatchNodeIds(props.plan, {
      objectiveId: filterMode.value === 'objective' ? filterValue.value : '',
      milestoneId: filterMode.value === 'milestone' ? filterValue.value : '',
      options: all,
    })
    const set = new Set(ids)
    return all.filter(o => set.has(o.node_id))
  }
  return all
})

watch([filterMode, filterValue, options], () => {
  const next: Record<string, boolean> = {}
  for (const option of filteredOptions.value) {
    next[option.node_id] = included.value[option.node_id] !== false
  }
  included.value = next
}, { immediate: true })

watch(included, (map) => {
  authoring.selectedNodeIds.value = Object.entries(map)
    .filter(([, value]) => value)
    .map(([nodeId]) => nodeId)
}, { immediate: true, deep: true })

watch([() => authoring.entryRef.value, () => authoring.entryRole.value, () => authoring.entryUsageHint.value, () => authoring.operation.value],
  () => authoring.resetPreview(),
)

const npcOptions = computed<ActorViewOption[]>(() => actorViewOptions(props.plan))
const selectedNpc = computed<ActorViewOption | null>(
  () => npcOptions.value.find(npc => npc.npc_id === authoring.actorNpcId.value) || npcOptions.value[0] || null,
)
const npcWarnings = computed(() => selectedNpc.value ? actorViewWarnings(selectedNpc.value) : [])

watch(npcOptions, () => {
  if (!selectedNpc.value) return
  if (authoring.actorNpcId.value !== selectedNpc.value.npc_id) {
    authoring.actorNpcId.value = selectedNpc.value.npc_id
    authoring.knowledgeRefs.value = [...selectedNpc.value.knowledge_refs]
    authoring.dialogueRefs.value = [...selectedNpc.value.dialogue_refs]
  }
}, { immediate: true })

function toggleRef(key: 'knowledgeRefs' | 'dialogueRefs', refName: string, enabled: boolean) {
  const current = authoring[key].value
  const next = enabled ? Array.from(new Set([...current, refName])) : current.filter(item => item !== refName)
  authoring[key].value = next
}

const roleOptions = computed<DfSelectOption[]>(() =>
  (props.descriptor?.references.roles || []).map(role => ({ value: role, label: role })),
)
const operationOptions = computed<DfSelectOption[]>(() => [
  { value: 'upsert', label: t('importWorkbenchBatchUpsert') },
  { value: 'remove', label: t('importWorkbenchBatchRemove') },
])
const filterModeOptions = computed<DfSelectOption[]>(() => [
  { value: 'all', label: t('importWorkbenchFilterAll') },
  { value: 'chapter', label: t('importWorkbenchFilterChapter') },
  { value: 'objective', label: t('importWorkbenchFilterObjective') },
  { value: 'milestone', label: t('importWorkbenchFilterMilestone') },
])
const refPlaceholder = computed(() => (props.descriptor?.references.prefixes || []).join(', '))
const preview = computed(() => authoring.preview.value)
const hasConflict = computed(() => Boolean(preview.value && !preview.value.base_digest_matched))
</script>

<template>
  <div class="space-y-5 text-xs">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchBatchTitle') }}</h4>
        <span class="text-[var(--text-muted)]">{{ t('importWorkbenchBatchSelected', { count: authoring.selectedNodeIds.value.length }) }}</span>
      </div>
      <p class="text-[var(--text-secondary)]">{{ t('importWorkbenchBatchDesc') }}</p>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField :label="t('importWorkbenchFilterLabel')">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="filterMode" size="sm" :options="filterModeOptions" />
          </template>
        </DfField>
        <DfField v-if="filterMode === 'chapter'" :label="t('importWorkbenchFilterChapter')">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="filterValue" size="sm" :options="chapters" />
          </template>
        </DfField>
        <DfField v-else-if="filterMode === 'objective'" :label="t('importWorkbenchFilterObjective')">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="filterValue" size="sm" :options="objectives" />
          </template>
        </DfField>
        <DfField v-else-if="filterMode === 'milestone'" :label="t('importWorkbenchFilterMilestone')">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="filterValue" size="sm" :options="milestones" />
          </template>
        </DfField>
      </div>

      <div class="max-h-36 overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1.5">
        <div v-for="option in filteredOptions" :key="option.node_id" class="flex flex-wrap items-center justify-between gap-2">
          <span class="font-mono text-[11.5px] text-[var(--text-primary)]">{{ option.node_id }}</span>
          <span class="text-[11px] text-[var(--text-muted)]">{{ option.chapter_id }}</span>
          <DfSwitch
            :label="t('importWorkbenchBatchInclude', { node: option.node_id })"
            :model-value="included[option.node_id] !== false"
            :disabled="disabled"
            @update:model-value="included[option.node_id] = $event"
          />
        </div>
        <p v-if="!filteredOptions.length" class="text-[var(--text-muted)]">{{ t('importWorkbenchBatchNoNodes') }}</p>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <DfField :label="t('importWorkbenchBatchRef')">
          <template #default="{ id }">
            <DfInput
              :id="id"
              v-model="authoring.entryRef.value"
              :placeholder="refPlaceholder || t('importWorkbenchBatchRefHint')"
            />
          </template>
        </DfField>
        <DfField :label="t('importWorkbenchBatchRole')">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="authoring.entryRole.value" size="sm" :options="roleOptions" />
          </template>
        </DfField>
        <DfField :label="t('importWorkbenchBatchOperation')">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="authoring.operation.value" size="sm" :options="operationOptions" />
          </template>
        </DfField>
      </div>
      <DfField v-if="authoring.operation.value === 'upsert' || authoring.entryRole.value === 'reference'" :label="t('importWorkbenchBatchUsageHint')">
        <template #default="{ id }">
          <DfInput :id="id" v-model="authoring.entryUsageHint.value" />
        </template>
      </DfField>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton size="sm" variant="outline" :loading="authoring.previewing.value" :disabled="!authoring.canPreview.value" @click="authoring.previewBatch()">
          <Eye class="h-3.5 w-3.5" />
          <span>{{ t('importWorkbenchBatchPreview') }}</span>
        </DfButton>
        <DfButton size="sm" variant="primary" :loading="authoring.applyingBatch.value" :disabled="!authoring.canApplyBatch.value" @click="authoring.applyBatch()">
          <CheckCircle2 class="h-3.5 w-3.5" />
          <span>{{ t('importWorkbenchBatchConfirm') }}</span>
        </DfButton>
        <span v-if="preview && !preview.has_changes" class="text-[var(--text-muted)]">{{ t('importWorkbenchBatchNoChanges') }}</span>
      </div>

      <div v-if="preview" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2">
        <DfAlert v-if="hasConflict" variant="warning">{{ t('importWorkbenchBatchStale') }}</DfAlert>
        <DfAlert v-if="preview.issues.length" variant="danger">
          {{ t('importWorkbenchBatchIssues', { count: preview.issues.length }) }}: {{ preview.issues.map(i => i.code).join(', ') }}
        </DfAlert>
        <p v-if="preview.reference" class="text-[var(--text-secondary)]">
          {{ t('importWorkbenchBatchReferencePath', { name: preview.reference.name, path: preview.reference.section_path }) }}
        </p>
        <ul class="space-y-1">
          <li v-for="item in preview.diff" :key="item.node_id" class="flex flex-wrap items-center gap-2">
            <DfBadge size="sm" variant="info">{{ t(batchDiffStatusKey(item.status)) }}</DfBadge>
            <span class="font-mono text-[11.5px] text-[var(--text-primary)]">{{ item.node_id }}</span>
            <span class="text-[var(--text-muted)]">{{ item.chapter_id }}</span>
          </li>
        </ul>
        <p v-if="preview.excluded_targets.length" class="text-[var(--text-secondary)]">
          {{ t('importWorkbenchBatchExcluded', { ids: preview.excluded_targets.map(item => item.node_id).join(', ') }) }}
        </p>
        <p v-if="preview.affected_chapters.length || preview.affected_scenes.length" class="text-[var(--text-muted)]">
          {{ t('importWorkbenchBatchAffected', { chapters: preview.affected_chapters.join(', '), scenes: preview.affected_scenes.join(', ') }) }}
        </p>
      </div>
    </section>

    <section v-if="selectedNpc" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchActorTitle') }}</h4>
        <DfSelect
          v-model="authoring.actorNpcId.value"
          size="sm"
          :options="npcOptions.map(npc => ({ value: npc.npc_id, label: npc.name }))"
          :aria-label="t('importWorkbenchActorTitle')"
        />
      </div>
      <p class="text-[var(--text-secondary)]">{{ t('importWorkbenchActorDesc') }}</p>
      <DfAlert v-for="key in npcWarnings" :key="key" variant="warning">{{ t(key) }}</DfAlert>
      <div class="space-y-2">
        <div v-for="ref in selectedNpc.source_refs" :key="`${ref.ref}-${ref.role}`" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1.5">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="font-mono text-[11.5px] text-[var(--text-primary)]">{{ ref.ref }}</span>
            <DfBadge size="sm" :variant="ref.role === 'gm_guidance' ? 'danger' : 'neutral'">{{ ref.role }}</DfBadge>
          </div>
          <div class="flex flex-wrap gap-4">
            <DfSwitch
              :label="t('importWorkbenchActorKnowledge')"
              :model-value="authoring.knowledgeRefs.value.includes(ref.ref)"
              :disabled="disabled"
              @update:model-value="toggleRef('knowledgeRefs', ref.ref, $event)"
            />
            <DfSwitch
              :label="t('importWorkbenchActorDialogue')"
              :model-value="authoring.dialogueRefs.value.includes(ref.ref)"
              :disabled="disabled"
              @update:model-value="toggleRef('dialogueRefs', ref.ref, $event)"
            />
          </div>
        </div>
      </div>
      <DfButton size="xs" variant="primary" :loading="authoring.savingActorView.value" :disabled="disabled" @click="authoring.saveActorView()">
        <Save class="h-3.5 w-3.5" />
        <span>{{ t('importWorkbenchActorSave') }}</span>
      </DfButton>
    </section>
  </div>
</template>
