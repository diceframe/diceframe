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

export type ChoiceConfirmResult = 'confirm' | 'secondary' | 'cancel'

export interface ChoiceConfirmRequest {
  title: string
  content: string
  confirmText?: string
  confirmVariant?: 'primary' | 'danger'
  secondaryText?: string
  secondaryVariant?: 'outline' | 'danger' | 'ghost'
  cancelText?: string
  resolve: (choice: ChoiceConfirmResult) => void
}

let seq = 0

export const useToastStore = defineStore('toast', () => {
  const items = ref<ToastItem[]>([])
  const confirmReq = ref<ConfirmRequest | null>(null)
  const choiceReq = ref<ChoiceConfirmRequest | null>(null)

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

  function choose(opts: Omit<ChoiceConfirmRequest, 'resolve'>): Promise<ChoiceConfirmResult> {
    if (choiceReq.value) {
      const prev = choiceReq.value
      choiceReq.value = null
      prev.resolve('cancel')
    }
    return new Promise((resolve) => {
      choiceReq.value = { ...opts, resolve }
    })
  }

  function settleChoice(choice: ChoiceConfirmResult) {
    const req = choiceReq.value
    choiceReq.value = null
    req?.resolve(choice)
  }

  return {
    items,
    confirmReq,
    choiceReq,
    info: (t: string) => push('info', t),
    success: (t: string) => push('success', t),
    warning: (t: string) => push('warning', t),
    error: (t: string) => push('error', t, 4500),
    dismiss,
    confirm,
    settleConfirm,
    choose,
    settleChoice,
  }
})
