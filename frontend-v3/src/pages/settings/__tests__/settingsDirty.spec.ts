import { describe, expect, it } from 'vitest'
import type { AiProvider, AppConfig } from '@/api/types'
import {
  isAboutSectionDirty,
  isGameSectionDirty,
  isModelsSectionDirty,
  isNetworkSectionDirty,
  isProvidersDirty,
  isSecuritySectionDirty,
  isSharingSectionDirty,
  isVoiceSectionDirty,
} from '../settingsDirty'

describe('settingsDirty', () => {
  it('detects provider edits and unsaved secret keys without false positives', () => {
    const saved: AiProvider[] = [
      {
        id: 'openai',
        name: 'OpenAI',
        base_url: 'https://api.openai.com/v1',
        api_format: 'openai',
        models: ['gpt-4o'],
        model_capabilities: { 'gpt-4o': 'chat' },
      },
    ]
    const sameDrafts: AiProvider[] = [
      {
        id: 'openai',
        name: ' OpenAI ',
        base_url: 'https://api.openai.com/v1 ',
        api_format: 'openai',
        models: ['gpt-4o'],
        model_capabilities: { 'gpt-4o': 'chat' },
      },
    ]
    expect(isProvidersDirty(sameDrafts, saved, {})).toBe(false)
    expect(isProvidersDirty(sameDrafts, saved, { openai: '   ' })).toBe(false)
    expect(isProvidersDirty(sameDrafts, saved, { openai: 'sk-new' })).toBe(true)

    const edited = [{ ...sameDrafts[0]!, models: ['gpt-4o', 'o3-mini'] }]
    expect(isProvidersDirty(edited, saved, {})).toBe(true)
  })

  it('detects models section edits including nested llm_generation_options', () => {
    const saved: AppConfig = {
      llm_provider_ref: 'deepseek',
      model: 'deepseek-chat',
      fallback1_enabled: false,
      llm_generation_options: { temperature: 0.7 },
      narrative_max_tokens: 4096,
    }
    const cleanClone: AppConfig = {
      ...saved,
      llm_generation_options: { temperature: 0.7, top_p: null },
    }
    expect(isModelsSectionDirty(cleanClone, saved)).toBe(false)

    const changedModel: AppConfig = { ...saved, model: 'deepseek-reasoner' }
    expect(isModelsSectionDirty(changedModel, saved)).toBe(true)

    const changedTemp: AppConfig = { ...saved, llm_generation_options: { temperature: 0.9 } }
    expect(isModelsSectionDirty(changedTemp, saved)).toBe(true)
  })

  it('detects game, voice, network, sharing, security, and about edits', () => {
    const saved: AppConfig = {
      game_defaults: { narrative_perspective: 'auto', push_enabled: true },
      assistant_agent_max_tokens: 0,
      assistant_agent_task_max_tokens: 256000,
      tts_default_voice: 'zh-CN-XiaoxiaoNeural',
      proxy_enabled: false,
      public_base_url: 'https://table.example.com',
      web_cors_origins: '',
      update_channel: 'stable',
      test_timeout_seconds: 15,
    }

    expect(isGameSectionDirty({ ...saved }, saved)).toBe(false)
    expect(isGameSectionDirty({ ...saved, game_defaults: { ...saved.game_defaults, push_enabled: false } }, saved)).toBe(true)
    expect(isGameSectionDirty({
      ...saved,
      game_defaults: {
        ...saved.game_defaults,
        gm_style_override: { tone: 'dark', verbosity: 'normal', pace: 'normal', custom_instructions: '' },
      },
    }, saved)).toBe(true)

    expect(isVoiceSectionDirty({ ...saved }, saved)).toBe(false)
    expect(isVoiceSectionDirty({ ...saved, tts_gm_voice: 'zh-CN-YunxiNeural' }, saved)).toBe(true)

    const emptyNet = { proxyUrl: '', mirrorName: '', mirrorRaw: '', mirrorClone: '' }
    expect(isNetworkSectionDirty({ ...saved }, saved, emptyNet)).toBe(false)
    expect(isNetworkSectionDirty({ ...saved, proxy_enabled: true }, saved, emptyNet)).toBe(true)
    expect(isNetworkSectionDirty({ ...saved }, saved, { ...emptyNet, proxyUrl: 'http://127.0.0.1:7890' })).toBe(true)

    expect(isSharingSectionDirty({ ...saved }, saved)).toBe(false)
    expect(isSharingSectionDirty({ ...saved, public_base_url: 'https://new.example.com' }, saved)).toBe(true)

    expect(isSecuritySectionDirty({ newPass: '', confirmPass: '' })).toBe(false)
    expect(isSecuritySectionDirty({ newPass: 'secret', confirmPass: '' })).toBe(true)

    expect(isAboutSectionDirty({ ...saved }, saved)).toBe(false)
    expect(isAboutSectionDirty({ ...saved, test_timeout_seconds: 30 }, saved)).toBe(true)
  })
})
