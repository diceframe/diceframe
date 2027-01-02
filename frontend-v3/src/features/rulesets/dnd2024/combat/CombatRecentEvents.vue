<script setup lang="ts">
import { computed, ref } from 'vue'
import { ScrollText } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect, { type DfSelectOption } from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { formatCombatEventSummary } from './combatSupport'
import {
  auditActors,
  filterAuditEvents,
  replayEntries,
  type AuditCategory,
} from './combatAuditModel'

const props = withDefaults(defineProps<{
  events: JsonRecord[]
  floating?: boolean
}>(), {
  floating: false,
})

const { t } = useAppLocale()
const expanded = ref(false)
const category = ref<AuditCategory>('all')
const actor = ref('')
const query = ref('')
const chronological = ref(false)

const categories: AuditCategory[] = ['all', 'movement', 'attack', 'condition', 'spatial', 'turn', 'system']
const categoryOptions = computed<DfSelectOption[]>(() =>
  categories.map(key => ({ value: key, label: t(`combatAuditCategory_${key}`) })),
)
const actorOptions = computed<DfSelectOption[]>(() => [
  { value: '', label: t('combatAuditActorAll') },
  ...auditActors(props.events).map(name => ({ value: name, label: name })),
])
const filtered = computed(() => filterAuditEvents(props.events, {
  category: category.value,
  actor: actor.value,
  query: query.value,
  chronological: chronological.value,
}))
const rows = computed(() => chronological.value
  ? replayEntries(filtered.value)
  : filtered.value.map((event, index) => ({ seq: props.events.length - index, event })))
</script>

<template>
  <template v-if="props.events.length">
    <div v-if="floating" class="pointer-events-auto">
      <DfButton size="xs" variant="outline" class="px-2.5 py-1.5 text-[11px]" @click="expanded = !expanded">
        <ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('combatRecentEvents') }} ({{ props.events.length }})</span>
      </DfButton>
      <div
        v-if="expanded"
        class="mt-1.5 rounded-xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl p-2.5 space-y-2 max-h-56 overflow-y-auto"
      >
        <div class="flex flex-wrap gap-1.5">
          <DfSelect v-model="category" size="xs" :options="categoryOptions" :aria-label="t('combatAuditCategoryLabel')" />
          <DfSelect v-model="actor" size="xs" :options="actorOptions" :aria-label="t('combatAuditActorLabel')" />
        </div>
        <div class="flex items-center gap-2">
          <DfInput v-model="query" :placeholder="t('combatAuditQueryHint')" />
          <DfSwitch v-model="chronological" :label="t('combatAuditReplay')" />
          <span class="text-[11px] text-[var(--text-muted)]">{{ t('combatAuditReplay') }}</span>
        </div>
        <div v-for="row in rows" :key="String(row.event.event_id || row.seq)" class="text-[11px] text-[var(--text-secondary)]">
          <span class="font-mono text-[var(--text-muted)]">#{{ row.seq }}</span>
          {{ row.event.actor_name ? `${row.event.actor_name} · ` : '' }}{{ formatCombatEventSummary(row.event, t) }}
        </div>
        <p v-if="!rows.length" class="text-[11px] text-[var(--text-muted)]">{{ t('combatAuditNoMatches') }}</p>
      </div>
    </div>
    <div v-else class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-2">
      <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
        {{ t('combatRecentEvents') }}
      </div>
      <div class="flex flex-wrap gap-1.5">
        <DfSelect v-model="category" size="xs" :options="categoryOptions" :aria-label="t('combatAuditCategoryLabel')" />
        <DfSelect v-model="actor" size="xs" :options="actorOptions" :aria-label="t('combatAuditActorLabel')" />
        <DfSwitch v-model="chronological" :label="t('combatAuditReplay')" />
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('combatAuditReplay') }}</span>
      </div>
      <DfInput v-model="query" :placeholder="t('combatAuditQueryHint')" />
      <div v-for="row in rows" :key="String(row.event.event_id || row.seq)" class="text-xs text-[var(--text-secondary)] truncate">
        <span class="font-mono text-[var(--text-muted)]">#{{ row.seq }}</span>
        {{ row.event.actor_name ? `${row.event.actor_name} · ` : '' }}{{ formatCombatEventSummary(row.event, t) }}
      </div>
      <p v-if="!rows.length" class="text-[11px] text-[var(--text-muted)]">{{ t('combatAuditNoMatches') }}</p>
    </div>
  </template>
</template>
