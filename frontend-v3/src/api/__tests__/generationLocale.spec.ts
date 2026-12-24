import { expect, it, vi } from 'vitest'
import { LOCALE_OPTIONS } from '@/lib/i18n'
import { speechLocale } from '@/i18n/speechLocale'
import { generationApi } from '../modules/generation'

const send = vi.hoisted(() => vi.fn())
vi.mock('../client', () => ({ api: send }))

it.each(LOCALE_OPTIONS.map(option => option.value))('serializes the chosen language for every text generator (%s)', async language => {
  await generationApi.generateCharacter('Probe', 'rule', language)
  await generationApi.generateWorld('Probe', language)
  await generationApi.generateRule('Probe', language)
  await generationApi.generateText('Probe', '', language)
  expect(send).toHaveBeenCalledTimes(4)
  for (const [, request] of send.mock.calls) {
    expect(JSON.parse(request.body).language).toBe(language)
  }
  expect(speechLocale(language).split('-')[0]).toBe(language.split('-')[0])
})

it('leaves omitted language to HTTP negotiation', async () => {
  await generationApi.generateCharacter('Probe')
  await generationApi.generateWorld('Probe')
  await generationApi.generateRule('Probe')
  await generationApi.generateText('Probe')
  for (const [, request] of send.mock.calls) {
    expect(JSON.parse(request.body)).not.toHaveProperty('language')
  }
})
