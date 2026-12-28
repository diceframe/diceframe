<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { List } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'

interface OutlineItem {
  id: string
  label: string
  level: number
}

const props = withDefaults(defineProps<{
  open: boolean
  markdown: string
  stale?: boolean
}>(), {
  stale: false,
})

const emit = defineEmits<{ close: [] }>()
const { t } = useAppLocale()

const contentRef = ref<HTMLElement | null>(null)
const scrollRef = ref<HTMLElement | null>(null)
const outline = ref<OutlineItem[]>([])
const activeId = ref('')

const renderedHtml = computed(() => renderMarkdown(props.markdown))

function syncOutline() {
  if (!props.open || !props.markdown.trim()) {
    outline.value = []
    activeId.value = ''
    return
  }
  const root = contentRef.value
  if (!root) return
  const headings = Array.from(root.querySelectorAll<HTMLElement>('h1, h2, h3'))
  const items: OutlineItem[] = []
  for (const heading of headings) {
    const label = (heading.textContent || '').trim()
    if (!label) continue
    const id = `announcement-section-${items.length}`
    heading.id = id
    items.push({ id, label, level: Number(heading.tagName.slice(1)) })
  }
  outline.value = items
  activeId.value = items[0]?.id || ''
}

function scrollToSection(id: string) {
  activeId.value = id
  const root = scrollRef.value
  const target = contentRef.value?.querySelector<HTMLElement>(`#${id}`)
  if (!root || !target) return
  const top = target.getBoundingClientRect().top - root.getBoundingClientRect().top + root.scrollTop - 12
  root.scrollTo({ top: Math.max(0, top), behavior: 'smooth' })
}

function onContentScroll() {
  const root = scrollRef.value
  const content = contentRef.value
  if (!root || !content || !outline.value.length) return
  const rootTop = root.getBoundingClientRect().top
  let current = outline.value[0]?.id || ''
  for (const item of outline.value) {
    const target = content.querySelector<HTMLElement>(`#${item.id}`)
    if (!target) continue
    if (target.getBoundingClientRect().top - rootTop <= 36) current = item.id
    else break
  }
  activeId.value = current
}

onMounted(() => {
  syncOutline()
  void nextTick(syncOutline)
})

watch(
  () => [props.open, props.markdown] as const,
  () => { void nextTick(syncOutline) },
  { flush: 'post' },
)
</script>

<template>
  <DfModal :open="open" :title="t('announcementsTitle')" width="max-w-4xl" @close="emit('close')">
    <div v-if="!markdown.trim()" class="py-16 text-center text-xs text-[var(--text-muted)]">{{ t('none') }}</div>
    <div
      v-else
      class="grid md:h-[min(66dvh,620px)] md:min-h-[340px] gap-4"
      :class="outline.length ? 'md:grid-cols-[210px_minmax(0,1fr)]' : 'md:grid-cols-1'"
    >
      <aside
        v-if="outline.length"
        class="hidden min-h-0 flex-col rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/55 p-3 md:flex"
      >
        <div class="flex items-center gap-1.5 px-2 pb-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-[var(--text-muted)]">
          <List class="h-3.5 w-3.5" />
          <span>{{ t('announcementOutline') }}</span>
        </div>
        <nav
          class="min-h-0 flex-1 space-y-0.5 overflow-y-auto pr-1"
          :aria-label="t('announcementOutline')"
          data-testid="announcement-outline"
        >
          <button
            v-for="item in outline"
            :key="item.id"
            type="button"
            class="group flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left text-[12px] leading-snug transition-colors cursor-pointer"
            :class="[
              item.level >= 3 ? 'pl-5' : '',
              activeId === item.id
                ? 'bg-[var(--accent-soft)] font-semibold text-[var(--accent-strong)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]',
            ]"
            @click="scrollToSection(item.id)"
          >
            <span
              class="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full"
              :class="activeId === item.id ? 'bg-[var(--accent)]' : 'bg-[var(--text-muted)]/45 group-hover:bg-[var(--text-muted)]'"
            />
            <span class="min-w-0 break-words">{{ item.label }}</span>
          </button>
        </nav>
      </aside>

      <div class="flex min-h-0 min-w-0 flex-col">
        <div v-if="outline.length" class="mb-3 flex gap-1.5 overflow-x-auto pb-1 md:hidden">
          <button
            v-for="item in outline"
            :key="item.id"
            type="button"
            class="shrink-0 rounded-full border px-3 py-1.5 text-[11px] transition-colors cursor-pointer"
            :class="activeId === item.id
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] font-semibold text-[var(--accent-strong)]'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 text-[var(--text-secondary)]'"
            @click="scrollToSection(item.id)"
          >
            {{ item.label }}
          </button>
        </div>
        <div
          ref="scrollRef"
          class="min-h-0 flex-1 md:overflow-y-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/35 px-4 py-4 sm:px-5"
          @scroll="onContentScroll"
        >
          <p
            v-if="stale"
            class="mb-3 rounded-lg border border-[color-mix(in_srgb,var(--warning)_35%,transparent)] bg-[var(--warning-soft)] px-3 py-2 text-[11px] text-[var(--warning)]"
          >
            {{ t('announcementsStaleHint') }}
          </p>
          <div ref="contentRef" class="df-prose text-[13px]" v-html="renderedHtml" />
        </div>
      </div>
    </div>
  </DfModal>
</template>
