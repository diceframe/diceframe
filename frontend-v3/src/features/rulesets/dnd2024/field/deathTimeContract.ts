export interface RulesetDeadTime {
  target_id: string
  name: string
  died_at: number | null
  known: boolean
  dead_minutes: number | null
}

export interface DeathTimeSubmitPayload {
  type: 'character.death_time.set'
  target_id: string
  dead_minutes: number
  note?: string
}
