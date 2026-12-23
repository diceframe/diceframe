export interface VoiceChoiceOption {
  id: string
  name: string
  engine: string
  description: string
}

export function normalizeVoiceChoices(raw: Array<Record<string, unknown>> | null | undefined): VoiceChoiceOption[] {
  return (raw || [])
    .map(v => ({
      id: String(v.id || v.voice_id || v.name || '').trim(),
      name: String(v.name || v.label || v.id || '').trim(),
      engine: String(v.engine || '').trim(),
      description: String(v.description || '').trim(),
    }))
    .filter(v => Boolean(v.id))
}

export function filterVoiceChoicesForProvider(choices: VoiceChoiceOption[], provider: unknown): VoiceChoiceOption[] {
  const target = String(provider || 'browser')
  const matched = choices.filter(v => !v.engine || v.engine === target)
  return matched.length ? matched : choices
}

export function voiceChoiceLabel(choice: VoiceChoiceOption): string {
  return choice.name && choice.name !== choice.id ? `${choice.name} (${choice.id})` : choice.id
}
