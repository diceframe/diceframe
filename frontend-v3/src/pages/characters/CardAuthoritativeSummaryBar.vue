<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import type { CharacterCard } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'

const props = defineProps<{ card: CharacterCard }>()
const emit = defineEmits<{ 'level-up': [] }>()
const { t } = useAppLocale()

const summary = computed(() => {
  const rc = (props.card as unknown as Record<string, unknown>).ruleset_character as Record<string, unknown> | undefined
  if (!rc) return null
  const res = (rc.resources && typeof rc.resources === 'object' ? rc.resources : {}) as Record<string, unknown>
  const derived = (rc.derived && typeof rc.derived === 'object' ? rc.derived : {}) as Record<string, unknown>
  const build = (rc.build && typeof rc.build === 'object' ? rc.build : {}) as Record<string, unknown>
  const attrs = (rc.abilities && typeof rc.abilities === 'object' ? rc.abilities : rc.attributes || {}) as Record<string, unknown>
  return {
    level: Number(build.level ?? rc.level ?? props.card.level ?? 1),
    hp: res.hp ?? derived.hp,
    maxHp: derived.max_hp ?? res.max_hp,
    ac: derived.armor_class ?? derived.ac ?? res.armor_class ?? res.ac,
    attrs: Object.entries(attrs).map(([k, v]) => ({ key: localizeAttrKey(k, t), val: Number(v) })).filter(x => Number.isFinite(x.val)),
  }
})
</script>

<template>
  <div v-if="summary" class="rounded-xl border border-[var(--accent-border)]/50 bg-[var(--accent-soft)]/30 p-3.5 space-y-2.5 text-xs">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <strong class="text-[var(--accent-strong)]">Lv.{{ summary.level }}</strong>
        <span v-if="summary.maxHp" class="font-mono text-[var(--text-primary)]">HP {{ summary.hp ?? summary.maxHp }}/{{ summary.maxHp }}</span>
        <span v-if="summary.ac !== undefined" class="font-mono text-[var(--text-secondary)]">AC {{ summary.ac }}</span>
      </div>
      <DfButton size="xs" variant="outline" @click="emit('level-up')">{{ t('levelUpAction') }}</DfButton>
    </div>
    <div v-if="summary.attrs.length" class="flex flex-wrap gap-1.5">
      <span v-for="a in summary.attrs" :key="a.key" class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px]">
        {{ a.key }} <strong class="text-[var(--accent-strong)]">{{ a.val }}</strong>
      </span>
    </div>
  </div>
</template>
