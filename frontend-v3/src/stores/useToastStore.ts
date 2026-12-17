import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface ToastItem {
  id: number
  kind: 'info' | 'success' | 'warning' | 'error'
  text: string
}

export interface ConfirmRequest {
  title: string
  content: string
  confirmText?: string
  cancelText?: string
  danger?: boolean
  resolve: (value: boolean) => void
}

let seq = 0

export const useToastStore = defineStore('toast', () => {
  const items = ref<ToastItem[]>([])
  const confirmReq = ref<ConfirmRequest | null>(null)

  function push(kind: ToastItem['kind'], text: string, duration = 3200) {
    const id = ++seq
    items.value.push({ id, kind, text })
    window.setTimeout(() => {
      items.value = items.value.filter(i => i.id !== id)
    }, duration)
  }

  function dismiss(id: number) {
    items.value = items.value.filter(i => i.id !== id)
  }

  function confirm(opts: Omit<ConfirmRequest, 'resolve'>): Promise<boolean> {
    if (confirmReq.value) {
      const prev = confirmReq.value
      confirmReq.value = null
      prev.resolve(false)
    }
    return new Promise((resolve) => {
      confirmReq.value = { ...opts, resolve }
    })
  }

  function settleConfirm(ok: boolean) {
    const req = confirmReq.value
    confirmReq.value = null
    req?.resolve(ok)
  }

  return {
    items,
    confirmReq,
    info: (t: string) => push('info', t),
    success: (t: string) => push('success', t),
    warning: (t: string) => push('warning', t),
    error: (t: string) => push('error', t, 4500),
    dismiss,
    confirm,
    settleConfirm,
  }
})
