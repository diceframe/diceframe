import { h, ref } from 'vue'
import { NInput, type DialogOptions, type DialogReactive } from 'naive-ui'
import { i18n, type MessageKey } from '@/i18n'
import { getDialog } from './useNaiveBridge'

export interface PromptOptions {
  /** 提问文案，作为对话框标题展示。 */
  title?: string
  /** 可选补充说明，显示在输入框上方。 */
  content?: string
  defaultValue?: string
  positiveText?: string
  negativeText?: string
}

/**
 * 主题化文本输入对话框，替代原生 ``window.prompt``。
 *
 * 与 ``useConfirm`` 同一契约：返回 Promise，确认返回去除首尾空白的文本，
 * 取消/关闭/空输入返回 ``null``。Enter 等同确认。
 */
export function usePrompt() {
  const t = (key: MessageKey, params?: Record<string, string | number>) => i18n.global.t(key, params || {})
  function prompt(opts: PromptOptions): Promise<string | null> {
    const api = getDialog()
    return new Promise<string | null>((resolve) => {
      const value = ref(opts.defaultValue || '')
      let dialog: DialogReactive | undefined
      let settled = false
      const settle = (result: string | null) => {
        if (settled) return
        settled = true
        resolve(result)
      }
      const accept = () => {
        const text = value.value.trim()
        settle(text || null)
        dialog?.destroy()
      }
      const cfg: DialogOptions = {
        title: () => h('div', { class: 'confirm-title' }, opts.title?.trim() || t('confirmTitle')),
        content: () => h('div', { class: 'confirm-content' }, [
          opts.content ? h('p', { class: 'prompt-content' }, opts.content) : null,
          h(NInput, {
            value: value.value,
            autofocus: true,
            'onUpdate:value': (next: string) => { value.value = next },
            onKeydown: (event: KeyboardEvent) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                accept()
              }
            },
          }),
        ]),
        positiveText: opts.positiveText ?? t('ok'),
        negativeText: opts.negativeText ?? t('cancel'),
        maskClosable: false,
        closeOnEsc: true,
        positiveButtonProps: { type: 'primary' },
        negativeButtonProps: { secondary: true },
        onPositiveClick: () => { accept() },
        onNegativeClick: () => settle(null),
        onMaskClick: () => settle(null),
        onClose: () => settle(null),
      }
      dialog = api.warning(cfg)
    })
  }
  return { prompt }
}