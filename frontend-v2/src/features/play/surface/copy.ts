import type { Locale } from '@/i18n'

const labels: Record<Locale, string> = {
  'zh-CN': '当前场景',
  en: 'Current scene',
  ja: '現在のシーン',
  de: 'Aktuelle Szene',
  ru: 'Текущая сцена',
}

export function sceneLabel(locale: Locale): string {
  return labels[locale] || labels.en
}

const scenePanelEn = {
  title: 'Scenes',
  locations: 'Locations',
  tactical: 'Tactical boards',
  gallery: 'Scene gallery',
  openLarge: 'Open full map',
  background: 'Map background',
  open: 'Open',
  openInStage: 'Open in stage',
  backToStory: 'Back to story',
  retry: 'Retry',
  active: 'Active',
  empty: 'No tactical scenes yet. Create or import one from the tactical scene page.',
  manage: 'Manage scenes',
  loading: 'Loading…',
  gridless: 'Gridless',
}
type ScenePanelCopy = typeof scenePanelEn
const scenePanelCopies: Record<Locale, ScenePanelCopy> = {
  en: scenePanelEn,
  'zh-CN': { title: '场景', locations: '地点图', tactical: '战术棋盘', gallery: '场景画廊', openLarge: '打开大图', background: '地图背景', open: '打开', openInStage: '在舞台打开', backToStory: '返回故事', retry: '重试', active: '当前', empty: '还没有战术场景，可在战术场景页创建或导入。', manage: '管理场景', loading: '加载中…', gridless: '无网格' },
  ja: { title: 'シーン', locations: '地点図', tactical: '戦術ボード', gallery: 'シーンギャラリー', openLarge: '大きな地図を開く', background: 'マップ背景', open: '開く', openInStage: 'ステージで開く', backToStory: '物語に戻る', retry: '再試行', active: '現在', empty: '戦術シーンがまだありません。戦術シーンページで作成・インポートできます。', manage: 'シーンを管理', loading: '読み込み中…', gridless: 'グリッドなし' },
  de: { title: 'Szenen', locations: 'Orte', tactical: 'Taktikpläne', gallery: 'Szenengalerie', openLarge: 'Große Karte öffnen', background: 'Kartenhintergrund', open: 'Öffnen', openInStage: 'Auf der Bühne öffnen', backToStory: 'Zurück zur Geschichte', retry: 'Erneut', active: 'Aktiv', empty: 'Noch keine taktischen Szenen. Auf der Taktikszenen-Seite erstellen oder importieren.', manage: 'Szenen verwalten', loading: 'Lädt…', gridless: 'Ohne Raster' },
  ru: { title: 'Сцены', locations: 'Локации', tactical: 'Тактические карты', gallery: 'Галерея сцен', openLarge: 'Открыть большую карту', background: 'Фон карты', open: 'Открыть', openInStage: 'Открыть на сцене', backToStory: 'Вернуться к истории', retry: 'Повторить', active: 'Активна', empty: 'Тактических сцен пока нет. Создайте или импортируйте их на странице тактических сцен.', manage: 'Управление сценами', loading: 'Загрузка…', gridless: 'Без сетки' },
}
export function scenePanelCopy(locale: Locale): ScenePanelCopy { return scenePanelCopies[locale] || scenePanelEn }

const partyRailEn = {
  table: 'Table information', party: 'Party', members: 'Party members', recap: 'Rules recap', inviteHelp: 'Invitation details',
  human: 'Player', ai: 'AI companion', unclaimed: 'Unclaimed', generic: 'Generic rules', genericHint: 'Rules are provided by the current game service.',
}
type PartyRailCopy = typeof partyRailEn
const partyRailCopies: Record<Locale, PartyRailCopy> = {
  en: partyRailEn,
  'zh-CN': { table: '桌面信息', party: '队伍', members: '队伍成员', recap: '规则提示', inviteHelp: '邀请说明', human: '玩家', ai: 'AI 队友', unclaimed: '待认领', generic: '通用规则', genericHint: '规则由当前游戏服务提供。' },
  ja: { table: 'テーブル情報', party: 'パーティ', members: 'パーティメンバー', recap: 'ルール概要', inviteHelp: '招待の説明', human: 'プレイヤー', ai: 'AI 仲間', unclaimed: '未割り当て', generic: '汎用ルール', genericHint: 'ルールは現在のゲームサービスが提供します。' },
  de: { table: 'Tischinformationen', party: 'Gruppe', members: 'Gruppenmitglieder', recap: 'Regelübersicht', inviteHelp: 'Einladungsdetails', human: 'Spieler', ai: 'KI-Begleiter', unclaimed: 'Unbeansprucht', generic: 'Allgemeine Regeln', genericHint: 'Regeln werden vom aktuellen Spieldienst bereitgestellt.' },
  ru: { table: 'Информация о столе', party: 'Группа', members: 'Участники группы', recap: 'Сводка правил', inviteHelp: 'О приглашении', human: 'Игрок', ai: 'ИИ-напарник', unclaimed: 'Не занято', generic: 'Общие правила', genericHint: 'Правила предоставляет текущий игровой сервис.' },
}
export function partyRailCopy(locale: Locale): PartyRailCopy { return partyRailCopies[locale] || partyRailEn }

const composerDetails: Record<Locale, string> = {
  'zh-CN': '行动说明', en: 'Action details', ja: '行動の説明', de: 'Aktionsdetails', ru: 'Пояснение к действию',
}
export function composerDetailsLabel(locale: Locale): string { return composerDetails[locale] || composerDetails.en }

const combatComposerEn = {
  title: 'Combat communication',
  hint: 'Talk to the party here without triggering checks. Use the combat tool for mechanical actions.',
  placeholder: 'For example: I will hold it off—fall back!',
  tool: 'Combat',
  toolTitle: 'Open combat tool',
  send: 'Send',
  sending: 'Sending…',
  sent: 'Sent without spending an action or advancing the turn.',
  submitShortcut: '{modifier}+Enter to send',
}
type CombatComposerCopy = typeof combatComposerEn
const combatComposerCopies: Record<Locale, CombatComposerCopy> = {
  en: combatComposerEn,
  'zh-CN': { title: '战斗交流', hint: '这里可以说话或回复队友，不会触发检定；机械行动请打开战斗工具。', placeholder: '例如：我来挡住它，你先后退！', tool: '战斗工具', toolTitle: '打开战斗工具', send: '发送发言', sending: '发送中…', sent: '战斗发言已发送；不会消耗动作或推进回合。', submitShortcut: '{modifier}+Enter 发送' },
  ja: { title: '戦闘コミュニケーション', hint: 'ここでは判定を起こさずに発言・返信できます。機械的な行動は戦闘ツールを開いてください。', placeholder: '例：私が抑えるから、先に下がって！', tool: '戦闘ツール', toolTitle: '戦闘ツールを開く', send: '発言を送信', sending: '送信中…', sent: '戦闘発言を送信しました。アクション消費やターン進行はありません。', submitShortcut: '{modifier}+Enter で送信' },
  de: { title: 'Kampf-Kommunikation', hint: 'Hier sprechen oder antworten, ohne Würfe auszulösen. Mechanische Aktionen über das Kampfwerkzeug.', placeholder: 'Z. B.: Ich halte ihn auf – geh zurück!', tool: 'Kampf', toolTitle: 'Kampfwerkzeug öffnen', send: 'Senden', sending: 'Sendet…', sent: 'Gesendet, ohne eine Aktion zu verbrauchen oder den Zug voranzutreiben.', submitShortcut: '{modifier}+Enter zum Senden' },
  ru: { title: 'Боевое общение', hint: 'Здесь можно говорить и отвечать без проверок. Механические действия — через боевой инструмент.', placeholder: 'Например: я прикрою — отходи!', tool: 'Бой', toolTitle: 'Открыть боевой инструмент', send: 'Отправить', sending: 'Отправка…', sent: 'Отправлено без траты действия и продвижения хода.', submitShortcut: '{modifier}+Enter — отправить' },
}
export function combatComposerCopy(locale: Locale): CombatComposerCopy { return combatComposerCopies[locale] || combatComposerEn }
