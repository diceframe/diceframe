<script setup lang="ts">
import { computed, ref } from 'vue'
import { Crosshair, Gem, Scale, Shield } from 'lucide-vue-next'
import type { CharacterPortrait } from '@/api/types'
import DfPopover from '@/components/ui/DfPopover.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import CombatTreasurePanel from './CombatTreasurePanel.vue'
import ConditionAdjudicator, { type AdjudicableCondition } from './ConditionAdjudicator.vue'
import { actorConditionKeys, localizeCombatTerm } from './combatSupport'
import type { RulesetCombatActor, RulesetTreasureTable } from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  target: RulesetCombatActor | null
  portrait?: CharacterPortrait | null
  distanceFt: number
  ruleId?: string
  isGm?: boolean
  conditionCatalog?: AdjudicableCondition[]
  adjudicationTargets?: Array<{ id: string; name: string }>
  treasureTables?: RulesetTreasureTable[]
  treasureResult?: string
  busy?: boolean
}>(), {
  ruleId: '',
  isGm: false,
  conditionCatalog: () => [],
  adjudicationTargets: () => [],
  treasureTables: () => [],
  treasureResult: '',
  busy: false,
})

const treasureRef = defineModel<string>('treasureRef', { default: '' })

const emit = defineEmits<{
  'adjudicate-condition': [payload: JsonRecord]
  'roll-treasure': []
}>()

const { t } = useAppLocale()
const condOpen = ref(false)
const treasureOpen = ref(false)

const hpPct = computed(() => {
  const unit = props.target
  if (!unit) return 0
  const max = Math.max(1, Number(unit.max_hp || 1))
  return Math.min(100, Math.max(0, Math.round((Number(unit.hp ?? 0) / max) * 100)))
})
</script>

<template>
  <div
    v-if="target"
    class="rounded-2xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl p-3 space-y-2 shadow-[0_12px_28px_rgba(0,0,0,0.36)]"
    data-testid="combat-target-card"
  >
    <div class="flex items-center justify-between gap-2">
      <div class="flex items-center gap-2.5 min-w-0">
        <PortraitImage
          :portrait="portrait"
          :rule-id="ruleId"
          :seed="target.actor_id || target.name"
          :name="target.name"
          :fallback-mode="target.kind === 'enemy' ? 'hostile' : 'builtin'"
          :size="36"
          :class="target.kind === 'enemy' ? 'ring-2 ring-[var(--danger)]/70' : 'ring-2 ring-[var(--accent-border)]'"
        />
        <div class="min-w-0">
          <div class="flex items-center gap-1.5">
            <Crosshair class="h-3 w-3 text-[var(--danger)] shrink-0" />
            <strong class="text-xs font-bold text-[var(--text-primary)] truncate">{{ target.name }}</strong>
          </div>
          <div class="flex items-center gap-2 text-[11px] font-mono text-[var(--text-secondary)]">
            <span>HP {{ target.hp ?? '?' }}/{{ target.max_hp ?? '?' }}</span>
            <span v-if="(target.armor_class ?? target.ac) !== undefined" class="inline-flex items-center gap-0.5">
              <Shield class="h-3 w-3 opacity-75" />{{ target.armor_class ?? target.ac }}
            </span>
            <span v-if="distanceFt > 0" class="text-[var(--accent-strong)]">{{ distanceFt }} {{ t('combatFeetUnit') }}</span>
          </div>
        </div>
      </div>

      <!-- On-demand GM Tools (Condition Adjudicator & Treasure Roller) -->
      <div v-if="isGm && (conditionCatalog.length || treasureTables.length)" class="flex items-center gap-1 shrink-0">
        <DfPopover v-if="conditionCatalog.length" v-model:open="condOpen" side="bottom" align="end" width="w-[340px] max-w-[92vw]">
          <template #trigger>
            <button
              type="button"
              class="h-7 px-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--accent-strong)] hover:border-[var(--accent-border)] inline-flex items-center gap-1 cursor-pointer"
              data-testid="gm-condition-popover-btn"
            >
              <Scale class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
              <span>{{ t('combatGmConditionBtn') }}</span>
            </button>
          </template>
          <ConditionAdjudicator
            :conditions="conditionCatalog"
            :targets="adjudicationTargets"
            :busy="busy"
            @submit="condOpen = false; emit('adjudicate-condition', { type: 'gm_condition', ...$event })"
          />
        </DfPopover>

        <DfPopover v-if="treasureTables.length" v-model:open="treasureOpen" side="bottom" align="end" width="w-[300px] max-w-[90vw]">
          <template #trigger>
            <button
              type="button"
              class="h-7 w-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--accent-strong)] hover:border-[var(--accent-border)] grid place-items-center cursor-pointer"
              :title="t('combatTreasureTitle')"
            >
              <Gem class="h-3.5 w-3.5" />
            </button>
          </template>
          <CombatTreasurePanel
            v-model="treasureRef"
            :tables="treasureTables"
            :result="treasureResult"
            :busy="busy"
            @roll="emit('roll-treasure')"
          />
        </DfPopover>
      </div>
    </div>

    <!-- HP Progress Bar -->
    <div v-if="target.max_hp" class="h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
      <div
        class="h-full rounded-full transition-all"
        :class="target.kind === 'enemy' ? 'bg-[var(--danger)]' : 'bg-[var(--success)]'"
        :style="{ width: `${hpPct}%` }"
      />
    </div>

    <!-- Conditions Strip -->
    <div v-if="actorConditionKeys(target.conditions).length" class="flex flex-wrap gap-1">
      <span
        v-for="cond in actorConditionKeys(target.conditions)"
        :key="cond"
        class="px-1.5 py-0.5 rounded-md bg-[var(--danger-soft)] border border-[var(--danger)]/35 text-[10.5px] text-[var(--danger)]"
      >
        {{ localizeCombatTerm(cond, t) }}
      </span>
    </div>
  </div>
</template>
