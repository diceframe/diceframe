<script setup lang="ts">
import { computed } from 'vue'
import { RefreshCw, Shield, Skull, Sparkles, Swords, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { JsonRecord } from './api'

const props = defineProps<{
  proposal: JsonRecord
  busy?: boolean
}>()

const emit = defineEmits<{
  start: []
  replan: []
  dismiss: []
}>()

const { t } = useAppLocale()

const title = computed(() => String(props.proposal.title || props.proposal.name || t('rulesetPlanEncounter')))
const summary = computed(() => String(props.proposal.summary || props.proposal.description || props.proposal.reason || ''))
const difficulty = computed(() => String(props.proposal.difficulty || props.proposal.threat_level || ''))

const enemies = computed<JsonRecord[]>(() => {
  const list = props.proposal.enemies || props.proposal.creatures
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})
</script>

<template>
  <div class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-1)] p-4 space-y-3">
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div class="space-y-1 min-w-0">
        <div class="flex items-center gap-2 flex-wrap">
          <Sparkles class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
          <strong class="text-sm font-bold text-[var(--text-primary)]">{{ title }}</strong>
          <span
            v-if="difficulty"
            class="px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]"
          >
            {{ difficulty }}
          </span>
        </div>
        <p v-if="summary" class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ summary }}</p>
      </div>
      <button
        type="button"
        class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer shrink-0"
        @click="emit('dismiss')"
      >
        <X class="h-3.5 w-3.5" />
      </button>
    </div>

    <div v-if="enemies.length" class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <div
        v-for="(en, idx) in enemies"
        :key="String(en.id || idx)"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2.5 flex items-center justify-between gap-2 text-xs"
      >
        <div class="flex items-center gap-2 min-w-0">
          <Skull class="h-3.5 w-3.5 text-rose-400 shrink-0" />
          <div class="min-w-0">
            <div class="font-semibold text-[var(--text-primary)] truncate">
              {{ en.name || en.monster_ref || en.id }}
              <span v-if="Number(en.count || 1) > 1" class="text-[var(--accent-strong)] font-mono">×{{ en.count }}</span>
            </div>
            <div v-if="en.role || en.notes" class="text-[10.5px] text-[var(--text-muted)] truncate">
              {{ en.role || en.notes }}
            </div>
          </div>
        </div>
        <div class="flex items-center gap-1.5 shrink-0 font-mono text-[10.5px]">
          <span v-if="en.challenge_rating !== undefined" class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)]">
            CR {{ en.challenge_rating }}
          </span>
          <span v-if="en.hp !== undefined" class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] text-[var(--text-secondary)]">
            HP {{ en.hp }}
          </span>
          <span v-if="en.ac !== undefined || en.armor_class !== undefined" class="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] text-[var(--text-muted)]">
            <Shield class="h-2.5 w-2.5" />{{ en.ac ?? en.armor_class }}
          </span>
        </div>
      </div>
    </div>

    <div class="flex flex-wrap items-center justify-end gap-2 pt-1 border-t border-[var(--border-subtle)]">
      <DfButton size="xs" variant="outline" :loading="busy" @click="emit('replan')">
        <RefreshCw class="h-3.5 w-3.5" />
        <span>{{ t('rulesetPlanEncounter') }}</span>
      </DfButton>
      <DfButton size="xs" variant="primary" :loading="busy" :disabled="!enemies.length" @click="emit('start')">
        <Swords class="h-3.5 w-3.5" />
        <span>{{ t('combatStartAiEncounter') }}</span>
      </DfButton>
    </div>
  </div>
</template>
