import type { Locale } from '@/composables/useLocale'

const zh = {
  title: '手动投掷', request: '发起投掷', retry: '重试', empty: '手动投掷', history: '投掷记录',
  purpose: '用途', free: '自由投掷', check: '规则检定', contest: '对抗比较', target: '目标值', targetPlaceholder: '例如：15', comparison: '判定方向', auto: '按当前规则自动', atLeast: '达到目标即成功', atMost: '不超过目标即成功',
  pending: '等待投掷', resolved: '已完成', cancelled: '已取消', rollFor: '代投',
  gmOverride: 'GM 代投', requestNotice: 'GM 请求你进行一次投掷，请确认后提交结果。',
  cancel: '取消请求', pendingRoll: '待投掷', dialog: '发起手动投掷', label: '说明',
  labelPlaceholder: '例如：察觉检定', formula: '骰子公式', formulaHint: '例如 d20、d20+2、2d6+1、2d20kh1、1d8+1d6+2；自由投掷只记录骰值，规则检定会显示成败。', visibility: '可见范围',
  ability: '属性', skill: '技能', anyAbility: '按技能自带', anySkill: '不指定',
  checkHint: '选了技能就用角色的技能加值（含熟练）；只选属性就用属性修正；都不选则按骰子公式结算。',
  party: '全队可见', private: '仅目标可见', targets: '投掷角色', later: '稍后',
  send: '发送请求', sending: '发送中…', roll: '投掷', rolling: '投掷中…',
  chooseTarget: '请至少选择一名投掷角色。',
  tellAi: '将结果告知 AI', aiAlwaysIncluded: '规则检定与对抗比较的结果始终会告知 AI。',
  advSources: '优势来源（逗号分隔）', disSources: '劣势来源（逗号分隔）',
  passive: '被动检定', passiveHint: '被动检定不掷骰：用 10 + 该检定的修正直接与 DC 比较。',
  advTag: '优势', disTag: '劣势', passiveTag: '被动', cancelledTag: '优劣势抵消',
}
const en = {
  title: 'Manual rolls', request: 'Request roll', retry: 'Retry', empty: 'Manual roll', history: 'Roll history',
  pending: 'Pending', resolved: 'Resolved', cancelled: 'Cancelled', rollFor: 'Roll for',
  gmOverride: 'GM override', requestNotice: 'The GM requested a roll from you. Confirm it to submit the result.',
  cancel: 'Cancel request', pendingRoll: 'Pending roll', dialog: 'Request a manual roll',
  purpose: 'Purpose', free: 'Free roll', check: 'Rule check', contest: 'Contest', target: 'Target', targetPlaceholder: 'e.g. 15', comparison: 'Success direction', auto: 'Use current rules', atLeast: 'Meet or exceed target', atMost: 'Stay at or below target',
  label: 'Label', labelPlaceholder: 'e.g. Perception', formula: 'Dice formula', formulaHint: 'Examples: d20, d20+2, 2d6+1. Free rolls only record the result; checks also show success or failure.',
  visibility: 'Visibility', party: 'Party', private: 'Targets only', targets: 'Targets',
  ability: 'Ability', skill: 'Skill', anyAbility: 'From the skill', anySkill: 'None',
  checkHint: "A skill uses the character's skill bonus (proficiency included); an ability alone uses its modifier; neither falls back to the dice formula.",
  later: 'Later', send: 'Send request', sending: 'Sending…', roll: 'Roll',
  rolling: 'Rolling…', chooseTarget: 'Select at least one target.',
  tellAi: 'Tell the AI', aiAlwaysIncluded: 'Rule check and contest results are always shared with the AI.',
  advSources: 'Advantage sources (comma separated)', disSources: 'Disadvantage sources (comma separated)',
  passive: 'Passive check', passiveHint: 'A passive check rolls nothing: 10 + the check modifier is compared with the DC.',
  advTag: 'Advantage', disTag: 'Disadvantage', passiveTag: 'Passive', cancelledTag: 'Advantage and Disadvantage cancel',
}
export function manualRollsCopy(locale: Locale) { return locale === 'zh-CN' ? zh : en }

export function manualVerdictText(locale: Locale, value?: string): string {
  if (locale === 'zh-CN') return value === 'success' ? '成功' : value === 'failure' ? '失败' : value === 'winner' ? '胜者' : value === 'loss' ? '落败' : ''
  return value === 'success' ? 'success' : value === 'failure' ? 'failure' : value === 'winner' ? 'winner' : value === 'loss' ? 'loss' : ''
}