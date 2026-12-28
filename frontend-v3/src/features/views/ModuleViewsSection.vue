<script setup lang="ts">
import { ref, watch } from 'vue'
import { LayoutGrid } from 'lucide-vue-next'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { viewsApi } from './api'
import { surfaceComponent } from './surfaceRegistry'
import type { ViewActionPayload, ViewSurfaceProjection } from './types'

const props = defineProps<{
  moduleId: string
}>()

const { t, locale } = useAppLocale()
const toast = useToastStore()
const surfaces = ref<ViewSurfaceProjection[]>([])
const loading = ref(false)
let seq = 0

async function load() {
  const moduleId = String(props.moduleId || '')
  if (!moduleId) {
    surfaces.value = []
    return
  }
  const current = ++seq
  loading.value = true
  try {
    const res = await viewsApi.moduleViews(moduleId, { language: String(locale.value || '') })
    if (current !== seq) return
    surfaces.value = res?.ok === false ? [] : (res?.surfaces || [])
  } catch (err) {
    if (current !== seq) return
    surfaces.value = []
    toast.error(errorMessage(err))
  } finally {
    if (current === seq) loading.value = false
  }
}

function onPreviewAction(_payload: ViewActionPayload) {
  toast.info(t('views.previewActionHint'))
}

watch([() => props.moduleId, () => locale.value], () => {
  void load()
}, { immediate: true })
</script>

<template>
  <section v-if="surfaces.length" class="df-glass-panel rounded-2xl p-5 space-y-3" data-testid="module-views-section">
    <h2 class="df-display text-base font-bold text-[var(--text-primary)] inline-flex items-center gap-2">
      <LayoutGrid class="h-4 w-4 text-[var(--accent-strong)]" />
      <span>{{ t('views.sectionTitle') }}</span>
      <span class="text-xs font-normal text-[var(--text-muted)]">({{ surfaces.length }})</span>
    </h2>
    <p class="text-xs text-[var(--text-muted)]">{{ t('views.sectionHint') }}</p>
    <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
      <component
        :is="surfaceComponent(surface.surface)"
        v-for="surface in surfaces"
        :key="`${surface.surface}:${surface.view_id}`"
        :projection="surface"
        @action="onPreviewAction"
      />
    </div>
  </section>
</template>
