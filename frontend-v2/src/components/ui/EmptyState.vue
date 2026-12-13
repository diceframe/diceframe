<script setup lang="ts">
import type { Component } from 'vue'
import { Compass, BookOpen, ScrollText, Shield, Sparkles } from 'lucide-vue-next'

export type EmptyIconKind = 'table' | 'archive' | 'dossier' | 'map' | 'sparkles'

const props = withDefaults(defineProps<{
  title: string
  hint?: string
  kind?: EmptyIconKind
  icon?: Component
  artSrc?: string
  size?: 'sm' | 'md'
}>(), {
  hint: '',
  kind: 'archive',
  size: 'md',
})

const iconMap: Record<EmptyIconKind, Component> = {
  table: Compass,
  archive: BookOpen,
  dossier: ScrollText,
  map: Shield,
  sparkles: Sparkles,
}
</script>

<template>
  <section class="df-empty-state df-reveal" :class="{ 'is-sm': props.size === 'sm' }">
    <div class="df-empty-state__visual" aria-hidden="true">
      <img
        v-if="props.artSrc"
        :src="props.artSrc"
        alt=""
        loading="lazy"
        decoding="async"
        class="df-empty-state__art"
      />
      <span v-else class="df-empty-state__medallion">
        <component :is="props.icon || iconMap[props.kind]" :size="props.size === 'sm' ? 22 : 28" />
      </span>
    </div>
    <h3 class="df-empty-state__title">{{ props.title }}</h3>
    <p v-if="props.hint" class="df-empty-state__hint">{{ props.hint }}</p>
    <div v-if="$slots.actions" class="df-empty-state__actions">
      <slot name="actions" />
    </div>
  </section>
</template>

<style scoped>
.df-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  gap: 8px;
  padding: 28px 18px;
}
.df-empty-state.is-sm {
  gap: 6px;
  padding: 16px 12px;
}

.df-empty-state__visual {
  margin-bottom: 4px;
}

.df-empty-state__art {
  width: 96px;
  height: 96px;
  object-fit: contain;
  opacity: 0.92;
  filter: drop-shadow(0 8px 18px rgba(0, 0, 0, 0.4));
}
.df-empty-state.is-sm .df-empty-state__art {
  width: 64px;
  height: 64px;
}

.df-empty-state__medallion {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  border-radius: 999px;
  border: 1.5px solid color-mix(in srgb, var(--df-accent) 46%, var(--df-border-soft));
  background: radial-gradient(
    circle at 38% 30%,
    color-mix(in srgb, var(--df-accent) 18%, var(--df-surface-2)),
    var(--df-control-bg) 78%
  );
  color: var(--df-accent-strong);
  box-shadow: inset 0 1px 3px rgba(255, 245, 215, 0.16), 0 8px 20px rgba(0, 0, 0, 0.28);
}
.df-empty-state.is-sm .df-empty-state__medallion {
  width: 48px;
  height: 48px;
}

.df-empty-state__title {
  margin: 0;
  font-family: var(--df-font-title);
  font-size: 16px;
  color: var(--df-text);
}
.df-empty-state.is-sm .df-empty-state__title {
  font-size: 13.5px;
}

.df-empty-state__hint {
  margin: 0;
  max-width: 40ch;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--df-text-muted);
}
.df-empty-state.is-sm .df-empty-state__hint {
  font-size: 11.5px;
}

.df-empty-state__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 6px;
}
</style>
