<script setup lang="ts">
import { computed, ref } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

type ImagePromptField = 'style_prefix' | 'manual_rules' | 'manual_prompt' | 'auto_rules' | 'auto_prompt'
type ImagePromptConfigKey =
  | 'imagegen_style_prefix'
  | 'imagegen_manual_rules'
  | 'imagegen_manual_prompt'
  | 'imagegen_auto_rules'
  | 'imagegen_auto_prompt'

const PROMPT_KEYS: Record<ImagePromptField, ImagePromptConfigKey> = {
  style_prefix: 'imagegen_style_prefix',
  manual_rules: 'imagegen_manual_rules',
  manual_prompt: 'imagegen_manual_prompt',
  auto_rules: 'imagegen_auto_rules',
  auto_prompt: 'imagegen_auto_prompt',
}

const { locale, t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

const optimizingField = ref<ImagePromptField | null>(null)
const optimizerError = ref('')
const optimizerPreview = ref<{
  field: ImagePromptField
  source: string
  optimized: string
  stale: boolean
} | null>(null)

const disabled = computed(() => !store.config.imagegen_enabled)
const providers = computed(() => store.config.ai_providers || [])

const imagePromptLimit = computed(() => {
  if (String(store.config.imagegen_provider || '') === 'minimax') return 1500
  const provider = providers.value.find(p => p.id === String(store.config.imagegen_provider_ref || ''))
  if (String(store.config.imagegen_model || '') !== 'image-01') return 12000
  try {
    const hostname = new URL(String(provider?.base_url || '')).hostname.toLowerCase()
    return ['api.minimax.cn', 'api.minimaxi.com'].includes(hostname) ? 1500 : 12000
  } catch {
    return 12000
  }
})

function fieldVal(field: ImagePromptField): string {
  return String(store.config[PROMPT_KEYS[field]] || '')
}

function setFieldVal(field: ImagePromptField, val: string) {
  store.config[PROMPT_KEYS[field]] = val
}

function staticPromptChars(mode: 'manual' | 'auto'): number {
  const useManual = mode === 'manual' || Boolean(store.config.imagegen_auto_use_manual_prompt)
  const values = [
    fieldVal('style_prefix'),
    fieldVal(useManual ? 'manual_rules' : 'auto_rules'),
    fieldVal(useManual ? 'manual_prompt' : 'auto_prompt'),
  ].map(v => v.trim()).filter(Boolean)
  return values.join('\n\n').length
}

const manualStaticChars = computed(() => staticPromptChars('manual'))
const autoStaticChars = computed(() => staticPromptChars('auto'))
const budgetWarning = computed(() =>
  manualStaticChars.value > imagePromptLimit.value / 2 || autoStaticChars.value > imagePromptLimit.value / 2,
)

async function optimizePrompt(field: ImagePromptField) {
  const source = fieldVal(field).trim()
  if (!source || optimizingField.value) return
  optimizingField.value = field
  optimizerError.value = ''
  try {
    const res = await configApi.optimizeImagePrompt({
      field,
      text: source,
      language: locale.value,
    })
    const optimized = String(res.text || '').trim()
    if (!optimized) {
      toast.error(res.error || t('requestFailed'))
      return
    }
    optimizerPreview.value = {
      field,
      source,
      optimized,
      stale: fieldVal(field).trim() !== source,
    }
  } catch (err) {
    optimizerError.value = errorMessage(err)
    toast.error(optimizerError.value)
  } finally {
    optimizingField.value = null
  }
}

function applyOptimized() {
  const preview = optimizerPreview.value
  if (!preview || preview.stale) return
  setFieldVal(preview.field, preview.optimized)
  optimizerPreview.value = null
  toast.success(t('imagegenUseOptimized'))
}
</script>

<template>
  <div v-if="store.config.imagegen_enabled" class="space-y-2.5 pt-1">
    <!-- Style Prefix -->
    <div class="space-y-1">
      <div class="flex items-center justify-between gap-2">
        <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('imagegenStylePrefix') }}</label>
        <DfButton
          size="xs"
          variant="outline"
          :loading="optimizingField === 'style_prefix'"
          :disabled="disabled || !fieldVal('style_prefix').trim() || Boolean(optimizingField)"
          @click="optimizePrompt('style_prefix')"
        >
          <Sparkles class="h-3 w-3" />
          <span>{{ t('imagegenOptimizePrompt') }}</span>
        </DfButton>
      </div>
      <textarea
        :value="fieldVal('style_prefix')"
        rows="2"
        :placeholder="t('imagegenStylePrefixPlaceholder')"
        class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        @input="setFieldVal('style_prefix', ($event.target as HTMLTextAreaElement).value)"
      />
    </div>

    <!-- Advanced Image Prompt Settings (4 additional fields + size/quality/timeout) -->
    <details class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-2.5">
      <summary class="text-xs font-semibold text-[var(--text-primary)] cursor-pointer select-none">
        {{ t('imagegenAdvancedSettings') }}
      </summary>
      <div class="mt-2.5 space-y-2.5">
        <div class="flex items-center justify-between gap-2 text-xs">
          <span class="text-[var(--text-secondary)]">{{ t('imagegenAutoUseManualPrompt') }}</span>
          <DfSwitch
            :model-value="Boolean(store.config.imagegen_auto_use_manual_prompt)"
            @update:model-value="store.config.imagegen_auto_use_manual_prompt = $event"
          />
        </div>

        <!-- Manual Rules -->
        <div class="space-y-1">
          <div class="flex items-center justify-between gap-2">
            <label class="text-[11.5px] text-[var(--text-secondary)]">{{ t('imagegenManualRules') }}</label>
            <DfButton
              size="xs"
              variant="outline"
              :loading="optimizingField === 'manual_rules'"
              :disabled="disabled || !fieldVal('manual_rules').trim() || Boolean(optimizingField)"
              @click="optimizePrompt('manual_rules')"
            >
              <Sparkles class="h-3 w-3" />
              <span>{{ t('imagegenOptimizePrompt') }}</span>
            </DfButton>
          </div>
          <textarea
            :value="fieldVal('manual_rules')"
            rows="2"
            :placeholder="t('imagegenManualRulesPlaceholder')"
            class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 text-xs text-[var(--text-primary)] outline-none"
            @input="setFieldVal('manual_rules', ($event.target as HTMLTextAreaElement).value)"
          />
        </div>

        <!-- Manual Prompt -->
        <div class="space-y-1">
          <div class="flex items-center justify-between gap-2">
            <label class="text-[11.5px] text-[var(--text-secondary)]">{{ t('imagegenManualPrompt') }}</label>
            <DfButton
              size="xs"
              variant="outline"
              :loading="optimizingField === 'manual_prompt'"
              :disabled="disabled || !fieldVal('manual_prompt').trim() || Boolean(optimizingField)"
              @click="optimizePrompt('manual_prompt')"
            >
              <Sparkles class="h-3 w-3" />
              <span>{{ t('imagegenOptimizePrompt') }}</span>
            </DfButton>
          </div>
          <textarea
            :value="fieldVal('manual_prompt')"
            rows="2"
            :placeholder="t('imagegenManualPromptPlaceholder')"
            class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 text-xs text-[var(--text-primary)] outline-none"
            @input="setFieldVal('manual_prompt', ($event.target as HTMLTextAreaElement).value)"
          />
        </div>

        <p v-if="store.config.imagegen_auto_use_manual_prompt" class="text-[11px] text-[var(--text-muted)]">
          {{ t('imagegenAutoUsesManualHint') }}
        </p>

        <template v-else>
          <!-- Auto Rules -->
          <div class="space-y-1">
            <div class="flex items-center justify-between gap-2">
              <label class="text-[11.5px] text-[var(--text-secondary)]">{{ t('imagegenAutoRules') }}</label>
              <DfButton
                size="xs"
                variant="outline"
                :loading="optimizingField === 'auto_rules'"
                :disabled="disabled || !fieldVal('auto_rules').trim() || Boolean(optimizingField)"
                @click="optimizePrompt('auto_rules')"
              >
                <Sparkles class="h-3 w-3" />
                <span>{{ t('imagegenOptimizePrompt') }}</span>
              </DfButton>
            </div>
            <textarea
              :value="fieldVal('auto_rules')"
              rows="2"
              :placeholder="t('imagegenAutoRulesPlaceholder')"
              class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 text-xs text-[var(--text-primary)] outline-none"
              @input="setFieldVal('auto_rules', ($event.target as HTMLTextAreaElement).value)"
            />
          </div>

          <!-- Auto Prompt -->
          <div class="space-y-1">
            <div class="flex items-center justify-between gap-2">
              <label class="text-[11.5px] text-[var(--text-secondary)]">{{ t('imagegenAutoPrompt') }}</label>
              <DfButton
                size="xs"
                variant="outline"
                :loading="optimizingField === 'auto_prompt'"
                :disabled="disabled || !fieldVal('auto_prompt').trim() || Boolean(optimizingField)"
                @click="optimizePrompt('auto_prompt')"
              >
                <Sparkles class="h-3 w-3" />
                <span>{{ t('imagegenOptimizePrompt') }}</span>
              </DfButton>
            </div>
            <textarea
              :value="fieldVal('auto_prompt')"
              rows="2"
              :placeholder="t('imagegenAutoPromptPlaceholder')"
              class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 text-xs text-[var(--text-primary)] outline-none"
              @input="setFieldVal('auto_prompt', ($event.target as HTMLTextAreaElement).value)"
            />
          </div>
        </template>

        <div class="text-[11px] pt-1 border-t border-[var(--border-subtle)] space-y-0.5" :class="budgetWarning ? 'text-[var(--warning)]' : 'text-[var(--text-muted)]'">
          <span class="block font-medium">{{ t('imagegenPromptBudget', { limit: imagePromptLimit }) }}</span>
          <span class="block">{{ t('imagegenManualStaticChars', { count: manualStaticChars }) }} · {{ t('imagegenAutoStaticChars', { count: autoStaticChars }) }}</span>
        </div>

        <p v-if="optimizerError" class="text-[11px] text-[var(--danger)]">{{ optimizerError }}</p>

        <div class="grid grid-cols-2 gap-2 pt-1">
          <div class="space-y-1">
            <label class="text-[11px] text-[var(--text-muted)]">{{ t('imagegenSquareSize') }}</label>
            <DfInput v-model="store.config.imagegen_square_size" :placeholder="t('imagegenDefaultSizeHint')" />
          </div>
          <div class="space-y-1">
            <label class="text-[11px] text-[var(--text-muted)]">{{ t('imagegenLandscapeSize') }}</label>
            <DfInput v-model="store.config.imagegen_landscape_size" :placeholder="t('imagegenDefaultSizeHint')" />
          </div>
          <div class="space-y-1">
            <label class="text-[11px] text-[var(--text-muted)]">{{ t('imagegenQuality') }}</label>
            <DfInput v-model="store.config.imagegen_quality" />
          </div>
          <div class="space-y-1">
            <label class="text-[11px] text-[var(--text-muted)]">{{ t('imagegenTimeout') }}</label>
            <DfInput
              type="number"
              :model-value="Number(store.config.imagegen_timeout_seconds || 120)"
              @update:model-value="store.config.imagegen_timeout_seconds = Number($event) || 120"
            />
          </div>
        </div>
      </div>
    </details>

    <!-- Optimizer Preview Modal -->
    <DfModal
      :open="Boolean(optimizerPreview)"
      :title="t('imagegenOptimizePreview')"
      width="max-w-xl"
      @close="optimizerPreview = null"
    >
      <div v-if="optimizerPreview" class="space-y-3 text-xs">
        <div class="space-y-1">
          <span class="font-semibold text-[var(--text-secondary)]">
            {{ t('imagegenOptimizeOriginal') }} ({{ optimizerPreview.source.length }})
          </span>
          <textarea :value="optimizerPreview.source" readonly rows="4" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-[var(--text-secondary)] outline-none" />
        </div>
        <div class="space-y-1">
          <span class="font-semibold text-[var(--accent-strong)]">
            {{ t('imagegenOptimizeResult') }} ({{ optimizerPreview.optimized.length }})
          </span>
          <textarea :value="optimizerPreview.optimized" readonly rows="5" class="w-full rounded-lg border border-[var(--accent-border)] bg-[var(--bg-surface-2)] p-2.5 text-[var(--text-primary)] outline-none" />
        </div>
        <p v-if="optimizerPreview.stale" class="text-[var(--danger)]">{{ t('imagegenOptimizeStale') }}</p>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="optimizerPreview = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :disabled="Boolean(optimizerPreview?.stale)" @click="applyOptimized">
          {{ t('imagegenUseOptimized') }}
        </DfButton>
      </template>
    </DfModal>
  </div>
</template>
