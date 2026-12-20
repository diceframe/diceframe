<script setup lang="ts">
import { computed, ref } from 'vue'
import { Cpu, Play, ShieldAlert } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  projectId: string
  revision?: number
  manifestContent: string
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const toolName = ref('')
const argsJson = ref('{}')
const running = ref(false)
const testResult = ref<Record<string, unknown> | null>(null)

const manifestObj = computed<Record<string, unknown>>(() => {
  try {
    return JSON.parse(props.manifestContent || '{}') as Record<string, unknown>
  } catch {
    return {}
  }
})

const declaredTools = computed<string[]>(() => {
  const caps = Array.isArray(manifestObj.value.capabilities) ? manifestObj.value.capabilities.map(String) : []
  return caps.filter(c => c.startsWith('tool.'))
})

const declaredPermissions = computed<string[]>(() =>
  Array.isArray(manifestObj.value.permissions) ? manifestObj.value.permissions.map(String) : [],
)

async function runSandboxTest() {
  if (!props.projectId || running.value) return
  running.value = true
  testResult.value = null
  try {
    let parsedArgs: Record<string, unknown> = {}
    if (argsJson.value.trim()) {
      parsedArgs = JSON.parse(argsJson.value) as Record<string, unknown>
    }
    const targetTool = toolName.value.trim() || declaredTools.value[0] || undefined
    testResult.value = await catalogApi.creatorToolTest(props.projectId, {
      expected_revision: props.revision,
      tool: targetTool,
      arguments: parsedArgs,
    })
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    running.value = false
  }
}
</script>

<template>
  <div class="space-y-4 text-xs" data-testid="creator-toolkit-panel">
    <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-2">
        <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
          <Cpu class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('creatorToolkitDeclaredTools') }} ({{ declaredTools.length }})</span>
        </div>
        <div v-if="!declaredTools.length" class="text-[var(--text-muted)]">{{ t('creatorToolkitNoTools') }}</div>
        <div v-else class="flex flex-wrap gap-1.5">
          <button
            v-for="cap in declaredTools"
            :key="cap"
            type="button"
            class="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] font-mono text-[11px] text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer"
            @click="toolName = cap"
          >
            {{ cap }}
          </button>
        </div>
      </section>

      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-2">
        <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
          <ShieldAlert class="h-4 w-4 text-[var(--warning)]" />
          <span>{{ t('creatorToolkitPermissionsTitle') }} ({{ declaredPermissions.length }})</span>
        </div>
        <div v-if="!declaredPermissions.length" class="text-[var(--text-muted)]">{{ t('creatorToolkitNoPermissions') }}</div>
        <div v-else class="flex flex-wrap gap-1.5">
          <span
            v-for="perm in declaredPermissions"
            :key="perm"
            class="px-2 py-0.5 rounded-md bg-[var(--warning-soft)] text-[var(--warning)] font-mono text-[10.5px]"
          >
            {{ perm }}
          </span>
        </div>
      </section>
    </div>

    <!-- Sandbox Runner -->
    <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-3">
      <div class="flex items-center justify-between gap-2">
        <strong class="text-[var(--text-primary)]">{{ t('creatorToolkitSandboxTitle') }}</strong>
        <DfButton size="xs" variant="primary" :loading="running" @click="runSandboxTest">
          <Play class="h-3.5 w-3.5" />
          <span>{{ t('creatorToolkitRunTest') }}</span>
        </DfButton>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
        <label class="space-y-1">
          <span class="text-[11px] text-[var(--text-muted)]">{{ t('creatorToolkitToolNameLabel') }}</span>
          <DfInput v-model="toolName" :placeholder="declaredTools[0] || 'tool.example'" />
        </label>
        <label class="space-y-1 sm:col-span-2">
          <span class="text-[11px] text-[var(--text-muted)]">{{ t('creatorToolkitArgsLabel') }}</span>
          <DfInput v-model="argsJson" :placeholder="'{&quot;query&quot;: &quot;test&quot;}'" />
        </label>
      </div>
      <pre
        v-if="testResult"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/80 p-3 font-mono text-[11px] text-[var(--text-primary)] overflow-x-auto max-h-56"
      >{{ JSON.stringify(testResult, null, 2) }}</pre>
    </section>
  </div>
</template>
