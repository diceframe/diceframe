/**
 * Host-owned theme copy contract. Mirrors THEME_COPY_KEYS and the value rules in
 * src/plugin_host/theme_contract.py; tests/test_plugin_content_pack.py keeps both
 * lists identical. Themes may only restyle decorative overview copy.
 */
export const THEME_COPY_KEYS: ReadonlySet<string> = new Set([
  'overviewTitle',
  'overviewSubtitle',
  'archiveStats',
])

const MAX_THEME_COPY_TEXT = 300
// Vue-i18n interpolation/linked/plural syntax, markup, CSS escapes and control
// characters are not plain decorative copy.
const FORBIDDEN = /[<>{}\[\]|@$\\\u0000-\u001f\u007f]/

export function isThemeCopyKeyAllowed(key: unknown): key is string {
  return typeof key === 'string' && THEME_COPY_KEYS.has(key)
}

export function isThemeCopyValueAllowed(value: unknown): value is string {
  return (
    typeof value === 'string'
    && value.trim().length > 0
    && value.length <= MAX_THEME_COPY_TEXT
    && !FORBIDDEN.test(value)
  )
}