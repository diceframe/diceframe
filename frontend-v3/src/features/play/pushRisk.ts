import { generationApi } from '@/api/endpoints'

export interface PushRiskContext {
  locale: string
  skill?: string
  actorName?: string
  reason: string
  scene?: string
}

const LANGUAGE_NAMES: Record<string, string> = {
  'zh-CN': 'Simplified Chinese',
  en: 'English',
  ja: 'Japanese',
  de: 'German',
  ru: 'Russian',
}

export function buildPushRiskRequest(ctx: PushRiskContext): { prompt: string; systemHint: string; language: string } {
  const languageName = LANGUAGE_NAMES[ctx.locale] || 'English'
  const systemHint = [
    'You are the Keeper in a Call of Cthulhu style tabletop RPG.',
    'Given a failed check and the investigator\'s new approach, write ONE concise failure consequence for pushing the roll.',
    'It must be public at the table, concrete, fit the current scene, and avoid dice rolls, numbers, or rules jargon.',
    `Output plain text only, in ${languageName}. Maximum 60 words.`,
  ].join(' ')
  const lines = [
    ctx.skill ? `Check: ${ctx.skill}` : '',
    ctx.actorName ? `Actor: ${ctx.actorName}` : '',
    ctx.scene ? `Current scene: ${ctx.scene}` : '',
    `New approach: ${ctx.reason.trim()}`,
    'Failure consequence:',
  ].filter(Boolean)
  return { prompt: lines.join('\n'), systemHint, language: ctx.locale }
}

export async function suggestPushRisk(ctx: PushRiskContext): Promise<string> {
  const reason = String(ctx.reason || '').trim()
  if (!reason) return ''
  const req = buildPushRiskRequest({ ...ctx, reason })
  const res = await generationApi.generateText(req.prompt, req.systemHint, req.language)
  return String(res.text || res.content || '').trim()
}
