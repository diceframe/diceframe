<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { NButton } from 'naive-ui'
import { creatorApi } from '@/api/creator'
import { promptEnableAfterInstall } from '@/features/plugins/installEnable'
import SubmissionWizard from './SubmissionWizard.vue'

type PublishStep = 'idle' | 'running' | 'ok' | 'fail'

const props = defineProps<{
  projectId: string
  projectRevision?: number
  locale: string
}>()

const publishOpen = ref(false)
const publishBtnEl = ref<HTMLElement | null>(null)
const publishPopoverStyle = ref<Record<string, string>>({})

const publishValidate = ref<PublishStep>('idle')
const publishBuild = ref<PublishStep>('idle')
const publishSubmit = ref<PublishStep>('idle')
const publishErrors = ref<string[]>([])
const builtFileName = ref('')
const submissionPluginId = ref('')
const submissionVersion = ref('')

// 安装到本机：构建产物走与市场安装相同的宿主通道，装进本机插件目录
const installState = ref<'idle' | 'running' | 'ok' | 'fail'>('idle')
const installMessage = ref('')

function updatePublishPopoverPosition() {
  if (!publishBtnEl.value) {
    publishPopoverStyle.value = { top: '56px', right: '16px' }
    return
  }
  const rect = publishBtnEl.value.getBoundingClientRect()
  publishPopoverStyle.value = {
    top: `${rect.bottom + 8}px`,
    right: `${window.innerWidth - rect.right}px`,
  }
}

function openPublishPopover() {
  updatePublishPopoverPosition()
  publishOpen.value = true
}

let installResetTimer: ReturnType<typeof setTimeout> | null = null
function clearInstallResetTimer() {
  if (installResetTimer !== null) {
    clearTimeout(installResetTimer)
    installResetTimer = null
  }
}
onBeforeUnmount(clearInstallResetTimer)

async function runInstall() {
  if (!props.projectId || installState.value === 'running') return
  clearInstallResetTimer()
  installState.value = 'running'
  installMessage.value = ''
  const rev = props.projectRevision ?? 0
  try {
    const r = await creatorApi.install(props.projectId, rev)
    const installed = r.install || {}
    if (r.ok && installed.ok !== false) {
      installState.value = 'ok'
      installMessage.value = props.locale === 'zh-CN'
        ? `已安装${installed.id ? `：${installed.id}${installed.version ? ' v' + installed.version : ''}` : ''}，可在「内容 → 内容包」查看`
        : `Installed${installed.id ? `: ${installed.id}${installed.version ? ' v' + installed.version : ''}` : ''} — see Content → Packages`
      await promptEnableAfterInstall(installed as Parameters<typeof promptEnableAfterInstall>[0])
    } else {
      installState.value = 'fail'
      installMessage.value = installed.error || r.error || (r.errors || [])[0] || String(r)
    }
  } catch (e) {
    installState.value = 'fail'
    installMessage.value = String(e)
  }
  installResetTimer = setTimeout(() => {
    installResetTimer = null
    installState.value = 'idle'
    installMessage.value = ''
  }, 6000)
}

async function runPublish() {
  if (!props.projectId) return
  openPublishPopover()
  publishValidate.value = 'running'
  publishBuild.value = 'idle'
  publishSubmit.value = 'idle'
  publishErrors.value = []
  try {
    const r = await creatorApi.validate(props.projectId)
    const packageErrors = r.package_check && !r.package_check.ok
      ? r.package_check.errors.map(item => `${props.locale === 'zh-CN' ? '安装前检查' : 'Pre-install check'}：${item}`)
      : []
    if (r.ok && !packageErrors.length) publishValidate.value = 'ok'
    else {
      publishValidate.value = 'fail'
      publishErrors.value = packageErrors.length ? packageErrors : (r.errors || [])
      return
    }
  } catch (e) {
    publishValidate.value = 'fail'
    publishErrors.value = [String(e)]
    return
  }

  publishBuild.value = 'running'
  const rev = props.projectRevision ?? 0
  try {
    const response = await creatorApi.build(props.projectId, rev)
    const blob = await response.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    const filename = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] || `${props.projectId}.dfplugin`
    builtFileName.value = filename
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
    publishBuild.value = 'ok'
  } catch (e) {
    publishBuild.value = 'fail'
    publishErrors.value = [String(e)]
    return
  }

  publishSubmit.value = 'running'
  try {
    const r = await creatorApi.submission(props.projectId, rev)
    if (r.ok) {
      const sub = r.submission as Record<string, unknown> | null
      submissionPluginId.value = String(sub?.plugin_id || props.projectId)
      submissionVersion.value = String(sub?.release_tag || '1.0').replace(/^v/, '')
      publishSubmit.value = 'ok'
    } else {
      publishSubmit.value = 'fail'
      publishErrors.value = [r.error || '']
    }
  } catch (e) {
    publishSubmit.value = 'fail'
    publishErrors.value = [String(e)]
  }
}
</script>

<template>
  <div class="creator-publish-wrap">
    <button
      type="button"
      :class="['creator-head-btn', { active: installState !== 'idle' }]"
      :disabled="installState === 'running'"
      :title="installMessage"
      @click="runInstall"
    >
      {{ installState === 'running' ? (locale === 'zh-CN' ? '安装中…' : 'Installing…')
        : installState === 'ok' ? (locale === 'zh-CN' ? '已安装 ✓' : 'Installed ✓')
        : installState === 'fail' ? (locale === 'zh-CN' ? '安装失败 ✗' : 'Install failed ✗')
        : (locale === 'zh-CN' ? '安装到本机' : 'Install locally') }}
    </button>
    <button
      ref="publishBtnEl"
      type="button"
      :class="['creator-head-btn', 'creator-head-btn-primary', { active: publishOpen }]"
      @click="publishOpen ? (publishOpen = false) : runPublish()"
    >
      {{ locale === 'zh-CN' ? '发布' : 'Publish' }}
    </button>
  </div>
  <Teleport to="body">
    <template v-if="publishOpen">
      <div class="creator-publish-backdrop" @click.self="publishOpen = false" />
      <div class="creator-publish-popover" :style="publishPopoverStyle">
        <strong>{{ locale === 'zh-CN' ? '发布工程' : 'Publish project' }}</strong>
        <div class="creator-publish-steps">
          <div class="creator-publish-step" :class="`is-${publishValidate}`">
            <span class="creator-step-icon">{{ publishValidate === 'ok' ? '✓' : publishValidate === 'fail' ? '✗' : publishValidate === 'running' ? '…' : '①' }}</span>
            <span>{{ locale === 'zh-CN' ? '预检' : 'Validate' }}</span>
            <span v-if="publishValidate === 'ok'" class="creator-step-ok">{{ locale === 'zh-CN' ? '通过' : 'OK' }}</span>
            <span v-if="publishValidate === 'fail'" class="creator-step-fail">{{ locale === 'zh-CN' ? '未通过' : 'Failed' }}</span>
          </div>
          <div class="creator-publish-step" :class="`is-${publishBuild}`">
            <span class="creator-step-icon">{{ publishBuild === 'ok' ? '✓' : publishBuild === 'fail' ? '✗' : publishBuild === 'running' ? '…' : '②' }}</span>
            <span>{{ locale === 'zh-CN' ? '构建内容包' : 'Build' }}</span>
            <span v-if="publishBuild === 'ok'" class="creator-step-ok">{{ locale === 'zh-CN' ? '已下载' : 'Downloaded' }}</span>
          </div>
          <div class="creator-publish-step" :class="`is-${publishSubmit}`">
            <span class="creator-step-icon">{{ publishSubmit === 'ok' ? '✓' : publishSubmit === 'fail' ? '✗' : publishSubmit === 'running' ? '…' : '③' }}</span>
            <span>{{ locale === 'zh-CN' ? '准备投稿' : 'Submission' }}</span>
            <span v-if="publishSubmit === 'ok'" class="creator-step-ok">{{ locale === 'zh-CN' ? '已生成' : 'Ready' }}</span>
          </div>
        </div>
        <div v-if="publishSubmit === 'ok'" class="creator-submission-wizard">
          <SubmissionWizard :plugin-id="submissionPluginId || projectId" :version="submissionVersion || '1.0'" :file-name="builtFileName || ''" />
        </div>
        <div v-if="publishErrors.length" class="creator-publish-errors">
          <p v-for="(e, i) in publishErrors" :key="i" class="error-text">{{ e }}</p>
        </div>
        <div class="creator-publish-footer">
          <button
            v-if="publishValidate === 'fail' || publishBuild === 'fail' || publishSubmit === 'fail'"
            type="button"
            class="creator-retry-btn"
            @click="runPublish"
          >
            {{ locale === 'zh-CN' ? '重试' : 'Retry' }}
          </button>
          <NButton v-if="publishSubmit === 'ok'" size="small" secondary @click="publishOpen = false">
            {{ locale === 'zh-CN' ? '完成' : 'Done' }}
          </NButton>
        </div>
      </div>
    </template>
  </Teleport>
</template>

<style scoped>
.creator-head-btn { padding: .2rem .6rem; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md); background: transparent; color: var(--df-text-muted); font: .78rem/1 inherit; cursor: pointer; white-space: nowrap; }
.creator-head-btn:hover, .creator-head-btn.active { border-color: var(--df-interactive); color: var(--df-text); background: color-mix(in srgb, var(--df-interactive) 10%, transparent); }
.creator-head-btn-primary { border-color: color-mix(in srgb, var(--df-interactive) 50%, var(--df-border-soft)); color: var(--df-interactive-strong); }
.creator-publish-wrap { position: relative; display: inline-flex; gap: .35rem; }
.creator-publish-backdrop { position: fixed; inset: 0; z-index: 599; }
.creator-publish-popover { position: fixed; z-index: 600; width: min(400px, calc(100vw - 2rem)); max-height: 70vh; overflow-y: auto; padding: .9rem; border: 1px solid color-mix(in srgb, var(--df-interactive) 40%, var(--df-border-soft)); border-radius: var(--df-radius-lg); background: var(--df-surface-1); box-shadow: 0 8px 32px rgba(0,0,0,.28); }
.creator-publish-popover strong { display: block; font-size: .9rem; margin-bottom: .65rem; }
.creator-publish-steps { display: grid; gap: .5rem; }
.creator-publish-step { display: flex; align-items: center; gap: .5rem; font-size: .84rem; }
.creator-step-icon { width: 20px; height: 20px; display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; background: var(--df-surface-2); font-size: .78rem; font-weight: 700; flex: 0 0 auto; }
.is-ok .creator-step-icon { background: color-mix(in srgb, var(--df-success, #4caf50) 20%, var(--df-surface-2)); color: var(--df-success, #4caf50); }
.is-fail .creator-step-icon { background: color-mix(in srgb, var(--df-danger) 20%, var(--df-surface-2)); color: var(--df-danger-strong); }
.is-running .creator-step-icon { background: color-mix(in srgb, var(--df-interactive) 20%, var(--df-surface-2)); color: var(--df-interactive-strong); animation: creator-spin 1s linear infinite; }
@keyframes creator-spin { to { transform: rotate(360deg); } }
.creator-step-ok { margin-left: auto; color: var(--df-success, #4caf50); font-size: .76rem; font-weight: 700; }
.creator-step-fail { margin-left: auto; color: var(--df-danger-strong); font-size: .76rem; font-weight: 700; }
.creator-submission-wizard { margin-top: .65rem; padding-top: .65rem; border-top: 1px solid var(--df-border-soft); }
.creator-publish-errors p { margin: 0; font-size: .78rem; }
.creator-publish-footer { display: flex; justify-content: flex-end; gap: .5rem; margin-top: .6rem; }
.creator-retry-btn { padding: .25rem .6rem; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md); background: transparent; color: var(--df-text-muted); font: .82rem/1 inherit; cursor: pointer; }
</style>
