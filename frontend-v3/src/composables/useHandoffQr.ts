import { computed, nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
import { handoffApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { QrOffer, QrPreview, QrShareOptions, QrState } from '@/api/modules/handoff'
import { callAndroidHost, getAndroidHostTransport } from '@/lib/androidHostBridge'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

async function readQr(source: HTMLVideoElement | ImageBitmap) {
  const { default: jsQR } = await import('jsqr')
  const width = source instanceof HTMLVideoElement ? source.videoWidth : source.width
  const height = source instanceof HTMLVideoElement ? source.videoHeight : source.height
  if (!width || !height) return ''
  const canvas = document.createElement('canvas')
  const scale = Math.min(1, 1200 / Math.max(width, height))
  canvas.width = Math.round(width * scale)
  canvas.height = Math.round(height * scale)
  const ctx = canvas.getContext('2d')
  if (!ctx) return ''
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height)
  const frame = ctx.getImageData(0, 0, canvas.width, canvas.height)
  return jsQR(frame.data, frame.width, frame.height)?.data ?? ''
}

export function useHandoffQr(kind: QrShareOptions['kind'], received: (file: File, preview: QrPreview | null) => void) {
  const { t } = useAppLocale()
  const toast = useToastStore()
  const nativeAndroidScan = computed(() => getAndroidHostTransport() === 'message')
  const mode = ref<'send' | 'scan' | null>(null)
  const offer = shallowRef<QrOffer>()
  const state = ref<QrState>('waiting')
  const remaining = ref(0)
  const video = ref<HTMLVideoElement>()
  const busy = ref(false)
  const error = ref('')
  const repairing = ref(false)
  const repairResult = ref<boolean>()
  let generation = 0
  let stream: MediaStream | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let controller: AbortController | undefined
  let options: QrShareOptions | undefined

  function stopCamera() {
    stream?.getTracks().forEach(track => track.stop())
    stream = undefined
    if (video.value) video.value.srcObject = null
    clearTimeout(timer)
  }

  function close() {
    generation++
    repairing.value = false
    repairResult.value = undefined
    stopCamera()
    controller?.abort()
    if (offer.value && state.value === 'waiting') {
      void handoffApi.qrStatus(offer.value.id, true).catch(() => {})
    }
    options = undefined
    offer.value = undefined
    mode.value = null
    error.value = ''
    busy.value = false
  }
  onBeforeUnmount(close)

  async function repairFirewall() {
    const current = offer.value
    if (!current?.firewall_command || repairing.value || state.value !== 'waiting') return
    const run = generation
    repairing.value = true
    repairResult.value = undefined
    try {
      const result = await handoffApi.repairQrFirewall(current.id)
      if (generation === run) repairResult.value = result.repaired
    } catch {
      if (generation === run) repairResult.value = false
    } finally {
      if (generation === run) repairing.value = false
    }
  }

  async function share(payload: QrShareOptions, host?: string) {
    close()
    options = payload
    const run = generation
    mode.value = 'send'
    state.value = 'waiting'
    busy.value = true
    try {
      const data = await handoffApi.shareQr(payload, host)
      if (run !== generation) {
        void handoffApi.qrStatus(data.id, true).catch(() => {})
        return
      }
      offer.value = data
      remaining.value = data.ttl
      const deadline = Date.now() + data.ttl * 1000
      async function poll() {
        const prev = state.value
        try {
          const result = await handoffApi.qrStatus(data.id)
          if (generation !== run) return
          state.value = result.state
        } catch {
          if (generation !== run) return
        }
        remaining.value = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
        if (Date.now() > deadline + 300000) state.value = 'failed'
        if (!remaining.value && state.value === 'waiting') state.value = 'expired'
        if (prev !== 'sent' && state.value === 'sent') toast.success(t('handoffQrSent'))
        else if (prev !== 'failed' && state.value === 'failed') toast.error(t('handoffQrExpired'))
        if (state.value === 'waiting' || state.value === 'sending') timer = setTimeout(poll, 1500)
      }
      timer = setTimeout(poll, 1500)
    } catch (err) {
      if (run === generation) {
        const msg = errorMessage(err)
        error.value = msg
        toast.error(msg)
      }
    } finally {
      if (run === generation) busy.value = false
    }
  }

  async function receive(code: string, run: number) {
    if (run !== generation) return
    stopCamera()
    const validPrefix = code.startsWith('DFQR1:' + kind + ':') || code.startsWith('DFQR2:' + kind + ':')
    if (!validPrefix || code.length > 180) {
      const msg = t('handoffQrInvalid')
      error.value = msg
      toast.error(msg)
      return
    }
    error.value = ''
    busy.value = true
    controller = new AbortController()
    try {
      const result = await handoffApi.receiveQr(kind, code, controller.signal)
      if (run !== generation) return
      close()
      received(result.file, result.preview)
    } catch (err) {
      if (run === generation) {
        const msg = errorMessage(err)
        error.value = msg
        toast.error(msg)
      }
    } finally {
      if (run === generation) busy.value = false
    }
  }

  async function scanImage(file: File | null) {
    if (!file) return
    const run = ++generation
    stopCamera()
    busy.value = true
    try {
      const image = await createImageBitmap(file)
      let code: string
      try { code = await readQr(image) } finally { image.close() }
      await receive(code, run)
    } catch {
      if (run === generation) {
        const msg = t('handoffQrInvalid')
        error.value = msg
        toast.error(msg)
      }
    } finally {
      if (run === generation) busy.value = false
    }
  }

  async function scan() {
    close()
    const run = generation
    mode.value = 'scan'
    try {
      if (getAndroidHostTransport() === 'message') {
        const result = await callAndroidHost<{ cancelled: boolean; raw: string }>('scanQrCode', {
          title: kind === 'game' ? t('handoffQrReceiveGame') : t('handoffQrReceiveBackup'),
          hint: t('handoffQrScanHint'),
        }, { timeoutMs: 300000 })
        if (run !== generation) return
        if (result.data?.cancelled) return close()
        if (result.ok && result.data?.raw) return await receive(result.data.raw, run)
        const msg = result.error || t('handoffQrCamera')
        error.value = msg
        toast.error(msg)
        return
      }
      const media = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } })
      await nextTick()
      if (run !== generation || !video.value) {
        media.getTracks().forEach(track => track.stop())
        return
      }
      stream = media
      video.value.srcObject = media
      await video.value.play()
      async function tick() {
        if (run !== generation || !video.value) return
        const code = await readQr(video.value).catch(() => '')
        if (run !== generation) return
        if (code) return receive(code, run)
        timer = setTimeout(tick, 220)
      }
      void tick()
    } catch {
      if (run !== generation) return
      stopCamera()
      const msg = t('handoffQrCamera')
      error.value = msg
      toast.error(msg)
    }
  }

  function renew(host?: string | number) {
    if (options) void share(options, host ? String(host) : offer.value?.host)
  }

  return { repairFirewall, repairing, repairResult, mode, offer, state, remaining, video, busy, error, nativeAndroidScan, close, share, renew, scan, scanImage }
}
