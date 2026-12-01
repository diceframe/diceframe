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

const tools: Record<Locale, string> = {
  'zh-CN': '游戏工具', en: 'Game tools', de: 'Spielwerkzeuge', ja: 'ゲームツール', ru: 'Инструменты игры',
}
export function gameToolsLabel(locale: Locale): string { return tools[locale] || tools.en }

const partyRailEn = {
  table: 'Table information', party: 'Party', members: 'Party members', recap: 'Rules recap', inviteHelp: 'Invitation details', round: 'Round',
  human: 'Player', ai: 'AI companion', unclaimed: 'Unclaimed', generic: 'Generic rules', genericHint: 'Rules are provided by the current game service.',
}
type PartyRailCopy = typeof partyRailEn
const partyRailCopies: Record<Locale, PartyRailCopy> = {
  en: partyRailEn,
  'zh-CN': { table: '桌面信息', party: '队伍', members: '队伍成员', recap: '规则提示', inviteHelp: '邀请说明', round: '回合', human: '玩家', ai: 'AI 队友', unclaimed: '待认领', generic: '通用规则', genericHint: '规则由当前游戏服务提供。' },
  ja: { table: 'テーブル情報', party: 'パーティ', members: 'パーティメンバー', recap: 'ルール概要', inviteHelp: '招待の説明', round: 'ラウンド', human: 'プレイヤー', ai: 'AI 仲間', unclaimed: '未割り当て', generic: '汎用ルール', genericHint: 'ルールは現在のゲームサービスが提供します。' },
  de: { table: 'Tischinformationen', party: 'Gruppe', members: 'Gruppenmitglieder', recap: 'Regelübersicht', inviteHelp: 'Einladungsdetails', round: 'Runde', human: 'Spieler', ai: 'KI-Begleiter', unclaimed: 'Unbeansprucht', generic: 'Allgemeine Regeln', genericHint: 'Regeln werden vom aktuellen Spieldienst bereitgestellt.' },
  ru: { table: 'Информация о столе', party: 'Группа', members: 'Участники группы', recap: 'Сводка правил', inviteHelp: 'О приглашении', round: 'Раунд', human: 'Игрок', ai: 'ИИ-напарник', unclaimed: 'Не занято', generic: 'Общие правила', genericHint: 'Правила предоставляет текущий игровой сервис.' },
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
}
type CombatComposerCopy = typeof combatComposerEn
const combatComposerCopies: Record<Locale, CombatComposerCopy> = {
  en: combatComposerEn,
  'zh-CN': { title: '战斗交流', hint: '这里可以说话或回复队友，不会触发检定；机械行动请打开战斗工具。', placeholder: '例如：我来挡住它，你先后退！', tool: '战斗工具', toolTitle: '打开战斗工具', send: '发送发言', sending: '发送中…', sent: '战斗发言已发送；不会消耗动作或推进回合。' },
  ja: { title: '戦闘コミュニケーション', hint: 'ここでは判定を起こさずに発言・返信できます。機械的な行動は戦闘ツールを開いてください。', placeholder: '例：私が抑えるから、先に下がって！', tool: '戦闘ツール', toolTitle: '戦闘ツールを開く', send: '発言を送信', sending: '送信中…', sent: '戦闘発言を送信しました。アクション消費やターン進行はありません。' },
  de: { title: 'Kampf-Kommunikation', hint: 'Hier sprechen oder antworten, ohne Würfe auszulösen. Mechanische Aktionen über das Kampfwerkzeug.', placeholder: 'Z. B.: Ich halte ihn auf – geh zurück!', tool: 'Kampf', toolTitle: 'Kampfwerkzeug öffnen', send: 'Senden', sending: 'Sendet…', sent: 'Gesendet, ohne eine Aktion zu verbrauchen oder den Zug voranzutreiben.' },
  ru: { title: 'Боевое общение', hint: 'Здесь можно говорить и отвечать без проверок. Механические действия — через боевой инструмент.', placeholder: 'Например: я прикрою — отходи!', tool: 'Бой', toolTitle: 'Открыть боевой инструмент', send: 'Отправить', sending: 'Отправка…', sent: 'Отправлено без траты действия и продвижения хода.' },
}
export function combatComposerCopy(locale: Locale): CombatComposerCopy { return combatComposerCopies[locale] || combatComposerEn }
