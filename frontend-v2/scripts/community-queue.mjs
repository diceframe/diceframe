import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const registry = JSON.parse(fs.readFileSync(path.join(root, '../src/localization/registry.json'), 'utf8'))
const proposalsPath = path.join(root, 'src/i18n/community-proposals.json')

function catalog(locale) {
  const filename = path.join(root, `src/i18n/messages/${locale}.ts`)
  const tree = ts.createSourceFile(filename, fs.readFileSync(filename, 'utf8'), ts.ScriptTarget.Latest, true)
  const values = {}
  const visit = (object, prefix = '') => {
    for (const property of object.properties) {
      if (!ts.isPropertyAssignment(property)) throw new Error(`${locale}: catalog must use literal properties`)
      const key = prefix + property.name.text
      if (ts.isObjectLiteralExpression(property.initializer)) visit(property.initializer, `${key}.`)
      else if (ts.isStringLiteralLike(property.initializer)) values[key] = property.initializer.text
      else throw new Error(`${locale}: catalog value must be literal: ${key}`)
    }
  }
  const statement = tree.statements.find(node => ts.isVariableStatement(node))
  let object = statement.declarationList.declarations[0].initializer
  if (ts.isAsExpression(object)) object = object.expression
  visit(object, '')
  return values
}

const english = catalog('en')
const apiErrorKeys = Object.keys(english).filter(key => key.startsWith('apiErrors.'))
const proposals = fs.existsSync(proposalsPath)
  ? JSON.parse(fs.readFileSync(proposalsPath, 'utf8'))
  : {}

console.log(`${apiErrorKeys.length} apiErrors keys in the English source`)
for (const [locale, policy] of Object.entries(registry)) {
  if (policy.tier === 'core') continue
  const translated = catalog(locale)
  const proposed = proposals[locale] || {}
  const missing = apiErrorKeys.filter(key => !translated[key])
  const actionable = missing.filter(key => proposed[key.split('.').pop()])
  console.log(`\n${locale} (${policy.tier}, ${policy.status}): ${missing.length} apiErrors keys untranslated`)
  console.log(`  ${actionable.length} have a draft in src/i18n/community-proposals.json`)
  if (actionable.length) {
    const names = actionable.map(key => key.split('.').pop()).sort()
    console.log('  after reviewing each line: 1) copy the accepted values into the apiErrors block')
    console.log('  of src/i18n/messages/' + locale + '.ts, 2) record the review:')
    console.log(`    npm run locales:review -- --locale ${locale} --keys ${names.join(',')}`)
  }
  const unclaimed = Object.keys(proposed).filter(code => !english[`apiErrors.${code}`])
  if (unclaimed.length) console.log(`  note: ${unclaimed.length} proposals have no English source (stale): ${unclaimed.slice(0, 5).join(', ')}`)
}
console.log('\nProposals are drafts: they are not installed and not reviewed. Until a volunteer')
console.log('reviews them, the UI shows English (policy.ts filters by the reviewed fingerprint).')
