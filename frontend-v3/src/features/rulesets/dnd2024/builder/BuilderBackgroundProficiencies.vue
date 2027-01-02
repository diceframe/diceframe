<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import type { BuilderChoiceOption } from './builderTypes'

const props = defineProps<{
  background: BuilderChoiceOption | null
}>()

const { t } = useAppLocale()
const skillNames = computed(() => props.background?.granted_skills || [])
const toolNames = computed(() => props.background?.granted_tools || [])
const visible = computed(() => skillNames.value.length > 0 || toolNames.value.length > 0)
</script>

<template>
  <section
    v-if="visible"
    data-testid="background-proficiencies"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2"
  >
    <h4 class="text-xs font-semibold text-[var(--text-primary)]">
      {{ t('builderBackgroundProficiencies') }}<template v-if="background"> · {{ background.name }}</template>
    </h4>
    <div v-if="skillNames.length" class="flex flex-wrap items-center gap-1.5">
      <span class="text-[11px] text-[var(--text-muted)]">{{ t('builderBackgroundSkillsLabel') }}</span>
      <span
        v-for="name in skillNames"
        :key="`bg-skill-${name}`"
        data-testid="background-proficiency-skill"
        class="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs text-[var(--text-primary)]"
      >{{ name }}</span>
    </div>
    <div v-if="toolNames.length" class="flex flex-wrap items-center gap-1.5">
      <span class="text-[11px] text-[var(--text-muted)]">{{ t('builderBackgroundToolsLabel') }}</span>
      <span
        v-for="name in toolNames"
        :key="`bg-tool-${name}`"
        data-testid="background-proficiency-tool"
        class="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs text-[var(--text-primary)]"
      >{{ name }}</span>
    </div>
    <p class="text-[11px] text-[var(--text-muted)]">{{ t('builderBackgroundGrantedHint') }}</p>
  </section>
</template>
