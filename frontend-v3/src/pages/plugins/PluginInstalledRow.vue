<script setup lang="ts">
import { computed } from 'vue'
import { BookOpen, CloudDownload, Puzzle, RefreshCw, Settings2, Shield, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'
import type { PluginInfo } from '@/api/types'
import type { PluginUpdateInfo } from './pluginCatalog'

const props = defineProps<{
  plugin: PluginInfo
  busy: boolean
  taskRunning: boolean
  typeLabel: string
  updateInfo?: PluginUpdateInfo
}>()

const emit = defineEmits<{
  clearCache: []
  docs: []
  config: []
  restart: []
  update: []
  uninstall: []
  toggle: [running: boolean]
}>()

const { t } = useAppLocale()

const runtimeStatusLabel = computed(() => {
  const state = props.plugin.runtime_status?.state
  if (state === 'registered') return t('pluginRuntimeRegistered')
  if (state === 'failed') return t('pluginRuntimeRegistrationFailed')
  if (state === 'disabled') return t('pluginRuntimeDisabled')
  return t('pluginRuntimePending')
})

const runtimeStatusClass = computed(() => {
  const state = props.plugin.runtime_status?.state
  if (state === 'registered') return 'bg-[var(--accent-soft)] text-[var(--accent-strong)]'
  if (state === 'failed') return 'bg-[var(--danger-soft)] text-[var(--danger)]'
  return 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'
})

const moreItems = computed<DfMoreMenuItem[]>(() => {
  const items: DfMoreMenuItem[] = [
    { id: 'docs', label: t('pluginDocs'), icon: BookOpen, onSelect: () => emit('docs') },
  ]
  if (!props.updateInfo?.hasUpdate) {
    items.push({
      id: 'check-update',
      label: t('pluginCheckUpdate'),
      icon: CloudDownload,
      disabled: props.busy || props.taskRunning || Boolean(props.updateInfo?.blockedReason),
      onSelect: () => emit('update'),
    })
  }
  if (props.plugin.has_entrypoint && props.plugin.running) {
    items.push({ id: 'restart', label: t('pluginRestart'), icon: RefreshCw, disabled: props.busy, onSelect: () => emit('restart') })
  }
  if (props.plugin.id.includes('napcat')) {
    items.push({ id: 'clear-cache', label: t('pluginClearCardCache'), disabled: props.busy, onSelect: () => emit('clearCache') })
  }
  if (props.plugin.source !== 'builtin') {
    items.push({
      id: 'uninstall',
      label: t('uninstallPlugin'),
      icon: Trash2,
      danger: true,
      dividerBefore: true,
      disabled: props.busy,
      onSelect: () => emit('uninstall'),
    })
  }
  return items
})
</script>

<template>
  <article
    class="rounded-xl border bg-[var(--bg-surface-1)] px-4 py-3.5 flex flex-wrap sm:flex-nowrap items-center justify-between gap-4"
    :class="updateInfo?.hasUpdate ? 'border-[var(--warning)]/45' : 'border-[var(--border-subtle)]'"
  >
    <div class="flex items-start gap-3 min-w-0">
      <span class="h-9 w-9 rounded-lg bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] grid place-items-center text-[var(--accent-strong)] shrink-0"><Puzzle class="h-4 w-4" /></span>
      <div class="min-w-0">
        <div class="flex items-center gap-2 flex-wrap">
          <strong class="text-[14px] font-semibold text-[var(--text-primary)]">{{ plugin.name }}</strong>
          <span v-if="plugin.version" class="text-[11px] font-mono px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">v{{ plugin.version }}</span>
          <span v-if="plugin.source === 'builtin'" class="text-[11px] px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ t('builtin') }}</span>
          <span
            v-if="updateInfo?.hasUpdate"
            class="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-[var(--warning-soft)] text-[var(--warning)]"
          >
            {{ updateInfo.latestVersion && updateInfo.latestVersion !== updateInfo.installedVersion
              ? `v${updateInfo.installedVersion || plugin.version || '?'} → v${updateInfo.latestVersion}`
              : t('updateAvailable') }}
          </span>
          <span v-if="plugin.plugin_type" class="text-[11px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)]">{{ typeLabel }}</span>
        </div>
        <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ plugin.description || plugin.id }}</p>
        <div v-if="plugin.runtime_status" class="flex flex-wrap items-center gap-1.5 mt-1.5 text-[11px]">
          <span class="text-[10px] px-1.5 py-0.5 rounded font-medium" :class="runtimeStatusClass">{{ runtimeStatusLabel }}</span>
          <span v-if="plugin.runtime_status.runtime_id" class="font-mono text-[10px] text-[var(--text-muted)]">{{ plugin.runtime_status.runtime_id }}</span>
          <span v-if="plugin.runtime_status.error" class="text-[10px] text-[var(--danger)] break-all">{{ plugin.runtime_status.error }}</span>
        </div>
        <p v-if="updateInfo?.hasUpdate && updateInfo.needsCoreUpdate" class="text-[11px] text-[var(--warning)] mt-1">
          {{ t('pluginNeedsCoreUpdate', { version: updateInfo.minAppVersion || '' }) }}
        </p>
        <p v-else-if="updateInfo?.hasUpdate && updateInfo.verificationError" class="text-[11px] text-[var(--warning)] mt-1">
          {{ updateInfo.verificationError }}
        </p>
        <div v-if="plugin.permissions?.length" class="flex flex-wrap gap-1 mt-1.5">
          <span v-for="perm in plugin.permissions" :key="perm" class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10px] font-mono text-[var(--text-muted)]">
            <Shield class="h-2.5 w-2.5" />{{ perm }}
          </span>
        </div>
      </div>
    </div>
    <div class="flex flex-wrap items-center gap-2 shrink-0">
      <DfButton
        v-if="updateInfo?.hasUpdate"
        size="xs"
        :variant="updateInfo.blockedReason ? 'outline' : 'primary'"
        :disabled="Boolean(updateInfo.blockedReason)"
        :loading="busy || taskRunning"
        :title="`${t('pluginUpdateAction')} ${plugin.name || plugin.id}`"
        :aria-label="`${t('pluginUpdateAction')} ${plugin.name || plugin.id}`"
        @click="emit('update')"
      >
        <CloudDownload class="h-3.5 w-3.5" />
        <span>{{ t('update') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" @click="emit('config')"><Settings2 class="h-3.5 w-3.5" /><span>{{ t('pluginConfig') }}</span></DfButton>
      <DfSwitch v-if="plugin.has_entrypoint" :model-value="Boolean(plugin.running)" :disabled="busy" @update:model-value="emit('toggle', $event)" />
      <DfMoreMenu :items="moreItems" size="xs" icon-only width="w-44" :busy="busy" />
    </div>
    <div v-if="taskRunning" class="w-full space-y-1">
      <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t('updateInProgress') }}</span>
      <DfProgressBar :label="t('updateInProgress')" />
    </div>
  </article>
</template>
