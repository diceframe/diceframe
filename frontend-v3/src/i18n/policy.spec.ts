import { expect, it } from 'vitest'
import { effectiveUiLocale, reviewedCatalog, sourceFingerprint } from './policy'
import { DEFAULT_LOCALE, i18n, LOCALE_OPTIONS, normalizeLocale } from './index'

it('keeps the locale identity for content while paused UI falls back to English', () => {
  const policy = { ja: { status: 'paused' }, de: { status: 'active' } }
  expect(normalizeLocale('ja-JP')).toBe('ja')
  expect(normalizeLocale('pt_BR')).toBe('pt-BR')
  expect(DEFAULT_LOCALE).toBe('pt-BR')
  expect(LOCALE_OPTIONS.some(option => option.value === 'pt-BR')).toBe(true)
  expect(effectiveUiLocale('ja', policy)).toBe('en')
  expect(effectiveUiLocale('de', policy)).toBe('de')
})

it('uses English for untranslated pt-BR entries', () => {
  const previous = i18n.global.locale.value
  i18n.global.locale.value = 'pt-BR'
  try {
    expect(i18n.global.t('aboutFeature1')).toBe(
      'Create an adventure from one sentence, from cultivation fantasy to rainy cyberpunk investigations',
    )
  } finally {
    i18n.global.locale.value = previous
  }
})

it('keeps reviewed entries and falls back for stale, blank or missing entries', () => {
  const english = { label: 'Current', blank: 'Fallback', missing: 'Missing', nested: { key: 'New text' } }
  const translated = { label: '日本語', blank: ' ', nested: { key: '旧訳' } }
  const baseline = {
    label: sourceFingerprint('Current'),
    blank: sourceFingerprint('Fallback'),
    'nested.key': sourceFingerprint('Old text'),
  }
  expect(reviewedCatalog(english, translated, baseline)).toEqual({ label: '日本語' })
  expect(reviewedCatalog(english, translated, {
    ...baseline, 'nested.key': sourceFingerprint(english.nested.key),
  })).toEqual({ label: '日本語', nested: { key: '旧訳' } })
})
