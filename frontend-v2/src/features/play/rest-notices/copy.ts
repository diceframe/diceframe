import type { Locale } from '@/composables/useLocale'

const zh = {
  title: '休息动态', open: '休息动态', enabled: '显示休息提醒（仅自己）',
  empty: '暂无休息动态', view: '查看', mute: '不再提醒', close: '关闭通知',
  more: (count: number) => `还有 ${count} 条`, team: '队伍',
}
const en = {
  title: 'Rest activity', open: 'Rest activity', enabled: 'Show rest reminders (only me)',
  empty: 'No rest activity yet', view: 'View', mute: 'Mute reminders', close: 'Dismiss notification',
  more: (count: number) => `${count} more`, team: 'Party',
}
export function restNoticesCopy(locale: Locale) { return locale === 'zh-CN' ? zh : en }

const kinds: Record<string, { zh: string; en: string }> = {
  overnight: { zh: '过夜休息', en: 'overnight rest' },
  therapy: { zh: '治疗', en: 'therapy' },
  short: { zh: '短休息', en: 'short rest' },
  long: { zh: '长休息', en: 'long rest' },
}
const statuses: Record<string, { zh: string; en: string }> = {
  requested: { zh: '申请', en: 'requested' },
  settled: { zh: '结算完成', en: 'settled' },
  rejected: { zh: '申请已结束', en: 'ended' },
  error: { zh: '申请出错', en: 'error' },
}
export function restKindText(locale: Locale, kind: string): string {
  const entry = kinds[kind]
  return entry ? (locale === 'zh-CN' ? entry.zh : entry.en) : kind
}
export function restStatusText(locale: Locale, status: string): string {
  const entry = statuses[status]
  return entry ? (locale === 'zh-CN' ? entry.zh : entry.en) : status
}
export function restSeparator(locale: Locale): string { return locale === 'zh-CN' ? '、' : ', ' }