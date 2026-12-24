import console from 'node:console'
import { readFileSync, writeFileSync } from 'node:fs'
import process from 'node:process'
import { URL } from 'node:url'
import { sourceFingerprint } from '../src/i18n/fingerprint.mjs'

const registryPath = new URL('../../src/localization/registry.json', import.meta.url)
const registry = JSON.parse(readFileSync(registryPath, 'utf8'))
const localeRoot = new URL('../src/i18n/', import.meta.url)
const read = path => JSON.parse(readFileSync(new URL(path, localeRoot), 'utf8'))

function flatten(tree, prefix = '') {
  return Object.fromEntries(Object.entries(tree).flatMap(([key, value]) => {
    const full = prefix + key
    if (typeof value === 'string') return [[full, value]]
    return value && typeof value === 'object' ? Object.entries(flatten(value, full + '.')) : []
  }))
}

const [localeFlag, locale, keysFlag, ...keys] = process.argv.slice(2)
if (localeFlag !== '--locale' || !Object.hasOwn(registry, locale)
    || registry[locale].tier !== 'community' || keysFlag !== '--keys' || keys.length === 0) {
  console.error('Usage: npm run locales:review -- --locale <community-locale> --keys <key> [...]')
  process.exit(1)
}

const english = flatten(read('locales/en.json'))
const translations = flatten(read('locales/' + locale + '.json'))
for (const key of keys) {
  if (!Object.hasOwn(english, key) || !Object.hasOwn(translations, key) || !translations[key].trim()) {
    console.error('Review requires an English source and non-empty translation for ' + key)
    process.exit(1)
  }
}

const review = read('source-review.json')
const changes = review.reviews[locale] ?? {}
for (const key of keys) changes[key] = sourceFingerprint(english[key])
review.reviews[locale] = Object.fromEntries(Object.entries(changes).sort(([a], [b]) => a.localeCompare(b, 'en')))
writeFileSync(new URL('source-review.json', localeRoot), JSON.stringify(review, null, 2) + '\n')
