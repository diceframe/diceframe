<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { BookOpen, ExternalLink } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { contentPackRegistryGuideUrl, contentPackSubmissionUrl } from '@/lib/contentPackSubmission'
import { useAppLocale } from '@/lib/i18n'

const { locale, t } = useAppLocale()
const open = ref(false)
const trigger = ref<InstanceType<typeof DfButton> | null>(null)
const submissionUrl = contentPackSubmissionUrl()
const guideUrl = computed(() => contentPackRegistryGuideUrl(locale.value))

async function closeGuide() {
  open.value = false
  await nextTick()
  trigger.value?.$el.focus()
}
</script>

<template>
  <DfButton ref="trigger" size="sm" variant="outline" aria-haspopup="dialog" @click="open = true">
    <BookOpen class="h-4 w-4" aria-hidden="true" />
    <span>{{ t('moduleSubmissionGuideTitle') }}</span>
  </DfButton>

  <DfModal :open="open" size="lg" :title="t('moduleSubmissionGuideTitle')" :subtitle="t('moduleSubmissionGuideIntro')" @close="closeGuide">
    <ol class="space-y-4">
      <li class="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-3">
        <span aria-hidden="true" class="grid h-7 w-7 place-items-center rounded-full bg-[var(--accent-soft)] text-sm font-semibold text-[var(--accent-strong)]">1</span>
        <div>
          <h3 class="text-[15px] font-semibold text-[var(--text-primary)]">{{ t('moduleSubmissionPrepareTitle') }}</h3>
          <p class="mt-1 text-sm leading-relaxed text-[var(--text-secondary)]">{{ t('moduleSubmissionPrepareBody') }}</p>
          <RouterLink :to="{ name: 'creator' }" class="mt-2 inline-block text-sm font-medium text-[var(--accent-strong)] hover:underline">
            {{ t('moduleSubmissionOpenCreator') }}
          </RouterLink>
        </div>
      </li>
      <li class="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-3">
        <span aria-hidden="true" class="grid h-7 w-7 place-items-center rounded-full bg-[var(--accent-soft)] text-sm font-semibold text-[var(--accent-strong)]">2</span>
        <div>
          <h3 class="text-[15px] font-semibold text-[var(--text-primary)]">{{ t('moduleSubmissionReleaseTitle') }}</h3>
          <p class="mt-1 text-sm leading-relaxed text-[var(--text-secondary)]">{{ t('moduleSubmissionReleaseBody') }}</p>
        </div>
      </li>
      <li class="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-3">
        <span aria-hidden="true" class="grid h-7 w-7 place-items-center rounded-full bg-[var(--accent-soft)] text-sm font-semibold text-[var(--accent-strong)]">3</span>
        <div>
          <h3 class="text-[15px] font-semibold text-[var(--text-primary)]">{{ t('moduleSubmissionReviewTitle') }}</h3>
          <p class="mt-1 text-sm leading-relaxed text-[var(--text-secondary)]">{{ t('moduleSubmissionReviewBody') }}</p>
        </div>
      </li>
    </ol>
    <section class="mt-5 border-t border-[var(--border-subtle)] pt-4">
      <h3 class="text-[15px] font-semibold text-[var(--text-primary)]">{{ t('moduleSubmissionUpdateTitle') }}</h3>
      <p class="mt-1 text-sm leading-relaxed text-[var(--text-secondary)]">{{ t('moduleSubmissionUpdateBody') }}</p>
    </section>
    <template #footer>
      <div class="flex w-full flex-wrap items-center justify-between gap-x-5 gap-y-3 text-sm">
        <a :href="guideUrl" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-1.5 text-[var(--text-secondary)] hover:underline">
          {{ t('moduleSubmissionReadRules') }}
          <ExternalLink class="h-3.5 w-3.5" aria-hidden="true" />
        </a>
        <a :href="submissionUrl" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-strong)] hover:underline">
          {{ t('modulesSubmitDirect') }}
          <ExternalLink class="h-3.5 w-3.5" aria-hidden="true" />
        </a>
      </div>
    </template>
  </DfModal>
</template>
