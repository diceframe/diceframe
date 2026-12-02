<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { useLocale } from '@/composables/useLocale'

const emit = defineEmits<{ open: [] }>()
const { t } = useLocale()

const LEGACY_DISMISSED_KEY = 'overview_assistant_bubble_dismissed'
const BUBBLE_SNOOZE_UNTIL_KEY = 'overview_assistant_bubble_snooze_until'
const BUBBLE_SNOOZE_MS = 7 * 24 * 60 * 60 * 1000

// 旧版本的永久关闭标记继续生效，避免老用户突然被重新打扰。
function readDismissed(): boolean {
  try {
    if (localStorage.getItem(LEGACY_DISMISSED_KEY) === '1') return true
    const until = Number(localStorage.getItem(BUBBLE_SNOOZE_UNTIL_KEY) || 0)
    return Number.isFinite(until) && until > Date.now()
  } catch {
    return false
  }
}

function snoozeBubble() {
  try {
    localStorage.setItem(BUBBLE_SNOOZE_UNTIL_KEY, String(Date.now() + BUBBLE_SNOOZE_MS))
  } catch {
    // 写不进去就不持久化，不影响本 session 的关闭行为
  }
}

const visible = ref(!readDismissed())
const bubble = ref<HTMLElement | null>(null)

function dismiss() {
  visible.value = false
  snoozeBubble()
}

function chooseOpen() {
  dismiss()
  emit('open')
}

function dismissForPageInteraction(event: Event) {
  // A stray page click hides the hint for this session only; the explicit ×
  // (or opening the assistant) is what snoozes it for a week.
  if (visible.value && event.target instanceof Node && !bubble.value?.contains(event.target)) {
    visible.value = false
  }
}

onMounted(() => document.addEventListener('pointerdown', dismissForPageInteraction, true))
onUnmounted(() => document.removeEventListener('pointerdown', dismissForPageInteraction, true))
</script>

<template>
  <div v-if="visible" ref="bubble" class="overview-assistant-bubble-wrap">
    <button type="button" class="overview-assistant-bubble" data-df-ui="button" @click="chooseOpen">{{ t('assistantBubbleText') }}</button>
    <button type="button" class="overview-assistant-bubble-close" data-df-ui="button" :aria-label="t('close')" @click="dismiss">×</button>
  </div>
</template>

<style scoped>
/* 助手引导气泡：贴在悬浮圆钮左侧、垂直居中，不占上方空间。
   整段文字是打开助手的主动作；× 是独立的关闭按钮，关闭一周后再次出现。 */
.overview-assistant-bubble-wrap {
  position: fixed;
  right: calc(18px + 56px + 10px);
  bottom: var(--assistant-shell-entry-bottom, calc(30px + env(safe-area-inset-bottom)));
  z-index: 20;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 7px 8px 7px 14px;
  border: 1px solid color-mix(in srgb, var(--df-accent-strong) 45%, var(--df-border-soft));
  border-radius: 12px;
  background: linear-gradient(180deg, var(--df-surface-raised), var(--df-surface-2));
  color: var(--df-text);
  box-shadow: var(--df-shadow);
  animation: assistant-bubble-in .18s ease-out;
  pointer-events: none;
}

.overview-assistant-bubble {
  flex: 1 1 auto;
  min-width: 0;
  max-width: min(320px, calc(100vw - 120px));
  border: 0;
  border-radius: 6px;
  padding: 3px 4px;
  background: none;
  color: var(--df-text);
  font-family: var(--df-font-body);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.35;
  text-align: left;
  white-space: normal;
  cursor: pointer;
  pointer-events: auto;
  transition: background-color .15s ease, color .15s ease;
}

.overview-assistant-bubble:hover {
  background: var(--df-hover);
  color: var(--df-interactive-strong);
}

.overview-assistant-bubble:focus-visible {
  outline: 2px solid var(--df-interactive-strong);
  outline-offset: 2px;
}

.overview-assistant-bubble-close {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: 50%;
  padding: 0;
  background: transparent;
  color: var(--df-text-muted);
  font-family: var(--df-font-body);
  font-size: 16px;
  font-weight: 400;
  line-height: 1;
  cursor: pointer;
  pointer-events: auto;
  transition: background-color .15s ease, color .15s ease;
}

.overview-assistant-bubble-close:hover {
  background: var(--df-hover);
  color: var(--df-text);
}

.overview-assistant-bubble-close:focus-visible {
  outline: 2px solid var(--df-interactive-strong);
  outline-offset: 1px;
}

@keyframes assistant-bubble-in {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
}

@media (max-width: 700px) {
  .overview-assistant-bubble-wrap {
    right: calc(14px + 56px + 8px);
    bottom: var(--assistant-shell-entry-bottom, calc(76px + env(safe-area-inset-bottom)));
    max-width: calc(100vw - 28px);
  }

  .overview-assistant-bubble {
    max-width: min(260px, calc(100vw - 120px));
  }
}
</style>
