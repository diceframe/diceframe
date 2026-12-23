/** Shared item contract for DfMoreMenu; define page actions as data instead of hand-building popovers. */
import type { Component } from 'vue'

export interface DfMoreMenuItem {
  id: string
  label: string
  icon?: Component
  iconClass?: string
  class?: string
  danger?: boolean
  disabled?: boolean
  dividerBefore?: boolean
  onSelect: () => void | Promise<void>
}
