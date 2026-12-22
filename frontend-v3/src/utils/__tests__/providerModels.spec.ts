import { describe, expect, it } from 'vitest'
import {
  filterModelsByCapability,
  findProviderDependencies,
  groupModelsByVendor,
  isReasoningModel,
  modelCapability,
  providerTestTarget,
} from '../providerModels'

describe('providerModels utilities', () => {
  it('classifies model capabilities accurately with override support', () => {
    expect(modelCapability('gpt-4o-mini')).toBe('chat')
    expect(modelCapability('dall-e-3')).toBe('image')
    expect(modelCapability('flux-pro')).toBe('image')
    expect(modelCapability('text-embedding-3-small')).toBe('embedding')
    expect(modelCapability('bge-m3')).toBe('embedding')
    expect(modelCapability('whisper-large-v3')).toBe('asr')
    expect(modelCapability('gpt-4o-mini-tts')).toBe('tts')
    expect(modelCapability('custom-model', 'image')).toBe('image')
    expect(modelCapability('dall-e-3', 'chat')).toBe('chat')
    expect(modelCapability('custom-model', 'invalid')).toBe('chat')
  })

  it('detects reasoning models', () => {
    expect(isReasoningModel('deepseek-r1')).toBe(true)
    expect(isReasoningModel('o3-mini')).toBe(true)
    expect(isReasoningModel('gpt-4o')).toBe(false)
  })

  it('filters provider models by capability', () => {
    const provider = {
      models: ['gpt-4o', 'dall-e-3', 'bge-m3', 'whisper-1', 'tts-1', 'custom-img'],
      model_capabilities: { 'custom-img': 'image' },
    }
    expect(filterModelsByCapability(provider, 'chat')).toEqual(['gpt-4o'])
    expect(filterModelsByCapability(provider, 'image')).toEqual(['dall-e-3', 'custom-img'])
    expect(filterModelsByCapability(provider, 'embedding')).toEqual(['bge-m3'])
    expect(filterModelsByCapability(provider, 'asr')).toEqual(['whisper-1'])
    expect(filterModelsByCapability(provider, 'tts')).toEqual(['tts-1'])
  })

  it('finds all dependent capability refs for a provider', () => {
    const deps = findProviderDependencies(
      {
        llm_provider_ref: 'openai',
        check_provider_ref: 'deepseek',
        imagegen_provider_ref: 'openai',
        asr_provider_ref: 'openai',
      },
      'openai',
    )
    expect(deps.map(d => d.configKey)).toEqual([
      'llm_provider_ref',
      'imagegen_provider_ref',
      'asr_provider_ref',
    ])
  })

  it('groups models by vendor prefix', () => {
    const groups = groupModelsByVendor(['openai/gpt-4o', 'openai/o3', 'deepseek-chat'], 'Other')
    expect(groups).toEqual([
      { name: 'openai', models: ['openai/gpt-4o', 'openai/o3'] },
      { name: 'Other', models: ['deepseek-chat'] },
    ])
  })

  it('picks a chat model for connection tests and flags image-only providers', () => {
    const mixed = {
      models: ['doubao-seedream-5-5-261028', 'doubao-seed-chat'],
      model_capabilities: { 'doubao-seedream-5-5-261028': 'image', 'doubao-seed-chat': 'chat' },
    }
    expect(providerTestTarget(mixed, 'doubao-seedream-5-5-261028')).toEqual({ model: 'doubao-seed-chat', imageOnly: false })
    expect(providerTestTarget(mixed, 'doubao-seed-chat')).toEqual({ model: 'doubao-seed-chat', imageOnly: false })
    expect(providerTestTarget({
      models: ['doubao-seedream-5-5-261028'],
      model_capabilities: { 'doubao-seedream-5-5-261028': 'image' },
    }, '')).toEqual({ model: '', imageOnly: true })
    expect(providerTestTarget({ models: [], model_capabilities: {} }, '')).toEqual({ model: '', imageOnly: false })
  })
})
