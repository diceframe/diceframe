import type { Locale } from '@/i18n'
const zh = { title: '剧情到了岔路口', body: '叙事者认为「{node}」可以收束，但走向需要你来定：{reason}', open: '打开冒险面板' }
const values: Record<Locale, typeof zh> = {
  'zh-CN': zh,
  en: { title: 'The story has reached a fork', body: 'The narrator thinks "{node}" can wrap up, but the route is yours to pick: {reason}', open: 'Open the adventure panel' },
  ja: { title: '物語は分岐点に来ました', body: 'ナレーターは「{node}」を締められますが、進路はあなたの選択です：{reason}', open: '冒険パネルを開く' },
  de: { title: 'Die Geschichte ist an einer Gabelung', body: 'Die Erzählstimme hält „{node}“ für abgeschlossen, der Weg ist aber deine Wahl: {reason}', open: 'Abenteuerpanel öffnen' },
  ru: { title: 'Сюжет подошёл к развилке', body: 'Рассказчик считает, что «{node}» можно завершить, но путь выбираешь ты: {reason}', open: 'Открыть панель приключения' },
}
export const choiceCardCopy = (locale: Locale) => values[locale]
