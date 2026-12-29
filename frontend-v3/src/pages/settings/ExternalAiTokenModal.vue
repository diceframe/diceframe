<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { KeyRound, ShieldAlert } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'
import type { McpTokenCreatePayload } from '@/api/endpoints'

const props = defineProps<{
  open: boolean
  availableDomains: string[]
  submitting: boolean
}>()

const emit = defineEmits<{
  close: []
  'update:open': [value: boolean]
  submit: [payload: McpTokenCreatePayload]
}>()

const { t } = useAppLocale()

const label = ref('')
const selectedDomains = ref<string[]>([])
const allowWrite = ref(false)
const allowDisclosure = ref(false)
const allowExternal = ref(false)
const allowDestructive = ref(false)
const expiresOption = ref('never')

const expiryOptions = computed(() => [
  { value: 'never', label: t('extAiExpiryNever') },
  { value: '24', label: t('extAiExpiry24h') },
  { value: '168', label: t('extAiExpiry7d') },
  { value: '720', label: t('extAiExpiry30d') },
  { value: '2160', label: t('extAiExpiry90d') },
])

const visibleDomains = computed(() =>
  props.availableDomains.filter(d => !d.startsWith('ruleset-')),
)

watch(() => props.open, (isOpen) => {
  if (!isOpen) return
  label.value = ''
  selectedDomains.value = []
  allowWrite.value = false
  allowDisclosure.value = false
  allowExternal.value = false
  allowDestructive.value = false
  expiresOption.value = 'never'
})

function toggleDomain(domain: string) {
  const idx = selectedDomains.value.indexOf(domain)
  if (idx >= 0) selectedDomains.value.splice(idx, 1)
  else selectedDomains.value.push(domain)
}

function clearDomains() {
  selectedDomains.value = []
}

function onSubmit() {
  const expiresHours = expiresOption.value === 'never' ? null : Number(expiresOption.value)
  emit('submit', {
    label: label.value.trim() || t('extAiDefaultTokenLabel'),
    domains: [...selectedDomains.value],
    allow_write: allowWrite.value,
    allow_disclosure: allowDisclosure.value,
    allow_external: allowExternal.value,
    allow_destructive: allowDestructive.value,
    expires_in_hours: expiresHours,
  })
}
</script>

<template>
  <DfModal
    :open="open"
    size="lg"
    :title="t('extAiCreateModalTitle')"
    :subtitle="t('extAiCreateModalSubtitle')"
    @update:open="emit('update:open', $event)"
    @close="emit('close')"
  >
    <div class="space-y-5">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <DfField :label="t('extAiTokenLabelField')" :hint="t('extAiTokenLabelHint')">
          <DfInput v-model="label" :placeholder="t('extAiTokenLabelPlaceholder')" maxlength="64" />
        </DfField>

        <DfField :label="t('extAiTokenExpiryField')" :hint="t('extAiTokenExpiryHint')">
          <DfSelect v-model="expiresOption" size="md" :aria-label="t('extAiTokenExpiryField')">
            <option v-for="opt in expiryOptions" :key="opt.value" :value="opt.value">
              {{ opt.label }}
            </option>
          </DfSelect>
        </DfField>
      </div>

      <div class="space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p class="text-sm font-medium text-[var(--text-primary)]">{{ t('extAiDomainsTitle') }}</p>
            <p class="text-xs text-[var(--text-muted)]">{{ t('extAiDomainsHint') }}</p>
          </div>
          <DfButton size="xs" :variant="selectedDomains.length === 0 ? 'accent-soft' : 'outline'" :aria-pressed="selectedDomains.length === 0" @click="clearDomains">
            {{ t('extAiDomainsAll') }}
          </DfButton>
        </div>
        <div class="flex flex-wrap gap-1.5 pt-1">
          <DfButton
            v-for="domain in visibleDomains"
            :key="domain"
            size="xs"
            :variant="selectedDomains.includes(domain) ? 'accent-soft' : 'outline'"
            :aria-pressed="selectedDomains.includes(domain)"
            @click="toggleDomain(domain)"
          >
            <span class="font-mono">{{ domain }}</span>
          </DfButton>
        </div>
      </div>

      <div class="space-y-2.5">
        <div>
          <p class="text-sm font-medium text-[var(--text-primary)]">{{ t('extAiPermissionsTitle') }}</p>
          <p class="text-xs text-[var(--text-muted)]">{{ t('extAiPermissionsHint') }}</p>
        </div>

        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 divide-y divide-[var(--border-subtle)]">
          <div class="flex items-center justify-between gap-4 px-3.5 py-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="text-sm font-medium text-[var(--text-primary)]">{{ t('extAiPermWrite') }}</span>
                <DfBadge variant="accent">write</DfBadge>
              </div>
              <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('extAiPermWriteDesc') }}</p>
            </div>
            <DfSwitch v-model="allowWrite" :label="t('extAiPermWrite')" />
          </div>

          <div class="flex items-center justify-between gap-4 px-3.5 py-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="text-sm font-medium text-[var(--text-primary)]">{{ t('extAiPermDisclosure') }}</span>
                <DfBadge variant="warning">disclosure</DfBadge>
              </div>
              <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('extAiPermDisclosureDesc') }}</p>
            </div>
            <DfSwitch v-model="allowDisclosure" :label="t('extAiPermDisclosure')" />
          </div>

          <div class="flex items-center justify-between gap-4 px-3.5 py-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="text-sm font-medium text-[var(--text-primary)]">{{ t('extAiPermExternal') }}</span>
                <DfBadge variant="info">external</DfBadge>
              </div>
              <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('extAiPermExternalDesc') }}</p>
            </div>
            <DfSwitch v-model="allowExternal" :label="t('extAiPermExternal')" />
          </div>

          <div class="flex items-center justify-between gap-4 px-3.5 py-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <ShieldAlert class="h-3.5 w-3.5 text-[var(--danger)] shrink-0" />
                <span class="text-sm font-medium text-[var(--text-primary)]">{{ t('extAiPermDestructive') }}</span>
                <DfBadge variant="danger">destructive</DfBadge>
              </div>
              <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('extAiPermDestructiveDesc') }}</p>
            </div>
            <DfSwitch v-model="allowDestructive" :label="t('extAiPermDestructive')" />
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <div class="flex items-center justify-end gap-2">
        <DfButton size="sm" variant="ghost" :disabled="submitting" @click="emit('close')">
          {{ t('cancel') }}
        </DfButton>
        <DfButton size="sm" variant="primary" :loading="submitting" @click="onSubmit">
          <KeyRound class="h-3.5 w-3.5" />
          <span>{{ t('extAiCreateSubmit') }}</span>
        </DfButton>
      </div>
    </template>
  </DfModal>
</template>
