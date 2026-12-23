<script setup lang="ts">
import { computed } from 'vue'
import { useTownStore } from '../store'
import TownIcon from './TownIcon.vue'

const store = useTownStore()

const timelineFrames = computed(() => store.activeTown?.timelineHistory ?? [])

function onReplayRange(e: Event) {
  const val = Number((e.target as HTMLInputElement).value)
  if (!store.replayMode) store.enterReplayMode()
  store.scrubReplay(val)
}
</script>

<template>
          <div class="tw-chronicle-rail">
            <button
              data-df-ui="town"
              class="tw-live-chip"
              :class="{ live: !store.replayMode }"
              @click="store.replayMode ? store.exitReplayMode() : store.enterReplayMode()"
            >
              <span class="tw-live-led" />
              <span>{{ store.replayMode ? store.copy.v2.replayModeBtn : store.copy.v2.liveModeBtn }}</span>
            </button>
            <input
              type="range"
              min="0"
              :max="Math.max(0, timelineFrames.length - 1)"
              :value="store.replayMode ? store.replayIndex : timelineFrames.length - 1"
              class="tw-rail-slider"
              @input="onReplayRange"
            />
            <span class="tw-rail-count">
              {{ store.replayMode ? store.replayIndex + 1 : timelineFrames.length }}/{{ timelineFrames.length }}
            </span>
            <button
              data-df-ui="town"
              class="tw-fork-mini"
              :title="store.copy.v2.forkTimelineBtn"
              @click="store.forkCurrentTimeline()"
            >
              <TownIcon name="sparkles" :size="11" />
              <span>{{ store.copy.v2.forkTimelineBtn }}</span>
            </button>
          </div>
</template>

<style scoped>
.tw-chronicle-rail {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
  padding-top: 6px;
  border-top: 1px solid rgba(212, 166, 86, 0.18);
}

.tw-live-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 99px;
  border: 1px solid rgba(212, 166, 86, 0.34);
  background: rgba(28, 36, 52, 0.88);
  color: #d7ccb5;
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
}
.tw-live-chip.live {
  border-color: rgba(52, 211, 153, 0.5);
  color: #a7f3d0;
}
.tw-live-led {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #f59e0b;
}
.tw-live-chip.live .tw-live-led {
  background: #34d399;
}

.tw-rail-slider {
  flex: 1;
  accent-color: #d4a656;
  height: 4px;
  cursor: pointer;
}

.tw-rail-count {
  font-size: 10.5px;
  font-weight: 700;
  color: #9f9682;
  min-width: 34px;
  text-align: right;
}

.tw-fork-mini {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 7px;
  border: 1px solid rgba(212, 166, 86, 0.32);
  background: rgba(212, 166, 86, 0.12);
  color: #f2cf83;
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.tw-fork-mini:hover {
  border-color: #f2cf83;
  background: rgba(212, 166, 86, 0.22);
}

button,
input {
  pointer-events: auto;
}
</style>
