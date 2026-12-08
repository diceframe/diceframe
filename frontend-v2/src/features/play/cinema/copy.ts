import type { Locale } from '@/composables/useLocale'

const cinemaEn = {
  label: 'Reading',
  toggle: 'Focus reading: hide side panels and center the story (click again, or open a panel, to restore)',
}
type CinemaCopy = typeof cinemaEn
const cinemaCopies: Record<Locale, CinemaCopy> = {
  en: cinemaEn,
  'zh-CN': { label: '阅读', toggle: '沉浸阅读：隐藏两侧面板、叙事居中（再点一次或打开任一面板即恢复）' },
  ja: { label: '読書', toggle: '読書モード：両側のパネルを隠して物語を中央に（再クリックまたはパネルを開くと解除）' },
  de: { label: 'Lesen', toggle: 'Lesemodus: Seitenpaneele ausblenden, Geschichte zentrieren (erneut klicken oder ein Paneel öffnen)' },
  ru: { label: 'Чтение', toggle: 'Режим чтения: скрыть боковые панели и центрировать повествование (повторное нажатие или открытие панели вернёт вид)' },
}
export function cinemaModeCopy(locale: Locale): CinemaCopy { return cinemaCopies[locale] || cinemaEn }