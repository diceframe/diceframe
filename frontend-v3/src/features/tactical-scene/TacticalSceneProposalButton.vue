<script setup lang="ts">
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import { Loader2, RefreshCw, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { catalogApi } from '@/api/modules/catalog'
import { generationApi } from '@/api/endpoints'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import {
  buildProposalSceneDocument,
  type ProposalBackground,
  type TacticalSceneProposal,
} from './tacticalSceneProposal'

const props = withDefaults(defineProps<{
  gameKey: string
  disabled?: boolean
}>(), { disabled: false })

const emit = defineEmits<{
  applied: [sceneId: string]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const open = ref(false)
const loading = ref(false)
const applying = ref(false)
const applyingMode = ref<'image' | 'layout'>('layout')
const hint = ref('')
const error = ref('')
const proposal = ref<TacticalSceneProposal | null>(null)
const imagegenReady = ref(false)
const imagegenChecked = ref(false)

async function loadProposal() {
  if (!props.gameKey || loading.value) return
  loading.value = true
  error.value = ''
  try {
    const res = await catalogApi.proposeTacticalScene(props.gameKey, hint.value.trim())
    proposal.value = (res.proposal && typeof res.proposal === 'object')
      ? res.proposal as unknown as TacticalSceneProposal
      : null
    if (!proposal.value) error.value = t('requestFailed')
  } catch (err) {
    proposal.value = null
    error.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function refreshImagegenStatus() {
  try {
    const status = await generationApi.imageGenerationStatus()
    imagegenReady.value = Boolean(status?.available)
  } catch {
    imagegenReady.value = false
  } finally {
    imagegenChecked.value = true
  }
}

function openModal() {
  if (props.disabled) return
  open.value = true
  if (!proposal.value) void loadProposal()
  void refreshImagegenStatus()
}

async function apply(withImage: boolean) {
  if (!proposal.value || !props.gameKey || applying.value) return
  if (withImage && !imagegenReady.value) {
    toast.warning(t('tacticalAiBackdropNeedConfig'))
    return
  }
  applying.value = true
  applyingMode.value = withImage ? 'image' : 'layout'
  try {
    let background: ProposalBackground | null = null
    if (withImage) {
      const generated = await generationApi.generateImage(proposal.value.background_prompt, {
        purpose: 'map',
        aspect_ratio: '16:9',
      })
      const assetId = String(generated.asset_id || '')
      const url = String(generated.url || generated.image_url || '')
      if (!assetId && !url) throw new Error(t('requestFailed'))
      background = {
        asset_id: assetId || 'generated',
        digest: assetId,
        source_path: assetId ? `/api/generated-images/${assetId}` : url,
        mime: 'image/webp',
      }
    }
    const doc = buildProposalSceneDocument(proposal.value, background)
    const list = await catalogApi.tacticalScenes(props.gameKey)
    const created = await catalogApi.createTacticalScene(props.gameKey, doc, list.revision) as {
      scene_id?: string
      scene?: { canonical_id?: string }
    }
    const sceneId = String(created.scene_id || created.scene?.canonical_id || doc.canonical_id || '')
    toast.success(t('tacticalProposalApplied'))
    open.value = false
    if (sceneId) emit('applied', sceneId)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    applying.value = false
  }
}

function sideLabel(side: string): string {
  if (side === 'player') return t('tacticalProposalSidePlayer')
  if (side === 'companion') return t('tacticalProposalSideCompanion')
  if (side === 'enemy') return t('tacticalProposalSideEnemy')
  return t('tacticalProposalSideNeutral')
}
</script>

<template>
  <button
    type="button"
    :disabled="disabled"
    class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] disabled:opacity-50 cursor-pointer"
    :title="t('tacticalProposalBtn')"
    data-testid="tactical-proposal-btn"
    @click="openModal"
  >
    <Sparkles class="h-3.5 w-3.5" />
    <span class="hidden xl:inline">{{ t('tacticalProposalBtn') }}</span>
  </button>

  <DfModal
    :open="open"
    :title="t('tacticalProposalTitle')"
    size="lg"
    @update:open="open = $event"
  >
    <div class="space-y-4 text-xs">
      <div class="flex items-end gap-2">
        <label class="flex-1 space-y-1">
          <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('tacticalProposalHintLabel') }}</span>
          <DfInput
            v-model="hint"
            :placeholder="t('tacticalProposalHintPlaceholder')"
            :disabled="loading || applying"
            @keydown.enter.prevent="loadProposal"
          />
        </label>
        <DfButton size="sm" variant="outline" :loading="loading" :disabled="applying" @click="loadProposal">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('tacticalProposalRegenerate') }}</span>
        </DfButton>
      </div>

      <div v-if="loading" class="flex items-center gap-2 py-6 text-[var(--text-muted)]">
        <Loader2 class="h-4 w-4 animate-spin" />
        <span>{{ t('tacticalProposalLoading') }}</span>
      </div>
      <p v-else-if="error" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[var(--danger)]">{{ error }}</p>

      <template v-else-if="proposal">
        <div class="space-y-1">
          <h4 class="df-display text-sm font-bold text-[var(--text-primary)]">{{ proposal.title }}</h4>
          <p v-if="proposal.description" class="text-[var(--text-secondary)] leading-relaxed">{{ proposal.description }}</p>
        </div>
        <div class="flex flex-wrap gap-1.5 text-[11px]">
          <span class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] font-mono">{{ proposal.grid.columns }}×{{ proposal.grid.rows }}</span>
          <span class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-2)] border border-[var(--border-subtle)]">{{ t('tacticalProposalTokens') }} {{ proposal.tokens.length }}</span>
          <span class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-2)] border border-[var(--border-subtle)]">{{ t('tacticalProposalWalls') }} {{ proposal.walls.length }}</span>
          <span class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-2)] border border-[var(--border-subtle)]">{{ t('tacticalProposalLights') }} {{ proposal.lights.length }}</span>
        </div>
        <div v-if="proposal.tokens.length" class="space-y-1.5">
          <div class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('tacticalProposalTokens') }}</div>
          <div class="flex flex-wrap gap-1.5">
            <span
              v-for="(token, idx) in proposal.tokens"
              :key="idx"
              class="px-2 py-0.5 rounded-md bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px]"
            >
              {{ token.name }} · {{ sideLabel(token.side) }}
            </span>
          </div>
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-1">
          <div class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('tacticalProposalBackgroundPrompt') }}</div>
          <p class="text-[11px] leading-relaxed text-[var(--text-muted)]">{{ proposal.background_prompt }}</p>
        </div>
        <div v-if="imagegenChecked && !imagegenReady" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-1.5 text-[11px] leading-relaxed">
          <p class="text-[var(--text-secondary)]">{{ t('tacticalAiBackdropNeedConfig') }}</p>
          <p class="text-[var(--text-muted)]">{{ t('tacticalProposalBuiltinFallbackHint') }}</p>
          <RouterLink to="/settings?section=models" class="inline-flex text-[var(--accent-strong)] font-medium hover:underline" data-testid="tactical-proposal-image-settings">
            {{ t('settings') }}
          </RouterLink>
        </div>
      </template>
    </div>
    <template #footer>
      <DfButton variant="ghost" :disabled="applying" @click="open = false">{{ t('cancel') }}</DfButton>
      <DfButton
        v-if="imagegenReady"
        variant="outline"
        :loading="applying && applyingMode === 'layout'"
        :disabled="!proposal || loading || applying"
        @click="apply(false)"
      >
        {{ t('tacticalProposalApplyLayout') }}
      </DfButton>
      <DfButton
        v-if="imagegenReady"
        variant="primary"
        :loading="applying && applyingMode === 'image'"
        :disabled="!proposal || loading || applying"
        @click="apply(true)"
      >
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('tacticalProposalApplyImage') }}</span>
      </DfButton>
      <DfButton
        v-else
        variant="primary"
        :loading="applying && applyingMode === 'layout'"
        :disabled="!proposal || loading || applying || !imagegenChecked"
        @click="apply(false)"
      >
        {{ t('tacticalProposalApplyLayout') }}
      </DfButton>
    </template>
  </DfModal>
</template>
