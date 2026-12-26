/** GM-ARB: out-of-combat scene facts projected to the GM panel. */
export interface RulesetAmbientLightFact {
  level: string
  visibility?: string
}

export interface RulesetLightSourceFact {
  id: string
  label?: string
  radius_ft: number
  level: string
  ref?: string
  expires_at_minute?: number
  visibility?: string
}

export interface RulesetDiscoveryDcFact {
  dc: number
  reason: string
  visibility?: string
}

export interface RulesetSpecialSenseFact {
  actor_id: string
  code: string
  range_ft: number
  label?: string
  visibility?: string
}

export interface RulesetSceneFacts {
  scene_id?: string
  label?: string
  facts?: {
    ambient_light?: RulesetAmbientLightFact
    light_sources?: Record<string, RulesetLightSourceFact>
    discovery_dc?: RulesetDiscoveryDcFact
    special_senses?: Record<string, RulesetSpecialSenseFact>
  }
}

/** GM-ARB: the GM override catalogue row projected by field availability. */
export interface RulesetGmOverrideActor {
  actor_id: string
  name: string
}

export interface RulesetGmOverrideSpell {
  spell_ref: string
  name: string
  level: number
  casting_time: string
  ritual?: boolean
}

export interface RulesetGmOverrideAction {
  type: 'gm_spell_override'
  label?: string
  actor_id?: string
  expected_version?: number
  spells: RulesetGmOverrideSpell[]
  actors: RulesetGmOverrideActor[]
}
