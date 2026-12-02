export interface ThemeLayoutDirective {
  region: string
  hide?: boolean
  order?: number
}

interface RegionSpec {
  parent: string
}

/** Region ids are a host contract: unknown ids are ignored on both sides. */
const THEME_LAYOUT_REGIONS: Record<string, RegionSpec> = {
  'overview.hero': { parent: '.overview-main' },
  'overview.guide': { parent: '.overview-main' },
  'overview.featured': { parent: '.overview-main' },
  'overview.stats': { parent: '.overview-main' },
  'overview.library': { parent: '.overview-main' },
}

const ORDER_MIN = -100
const ORDER_MAX = 100

export function buildThemeLayoutCss(directives: ThemeLayoutDirective[] | undefined): string {
  const rules: string[] = []
  const flexParents = new Set<string>()
  for (const directive of directives || []) {
    const spec = THEME_LAYOUT_REGIONS[directive.region]
    if (!spec) continue
    const selector = `[data-df-theme-region="${directive.region}"]`
    if (directive.hide === true) rules.push(`${selector}{display:none!important}`)
    if (typeof directive.order === 'number' && Number.isInteger(directive.order)) {
      const order = Math.max(ORDER_MIN, Math.min(ORDER_MAX, directive.order))
      rules.push(`${selector}{order:${order}!important}`)
      flexParents.add(spec.parent)
    }
  }
  for (const parent of flexParents) rules.unshift(`${parent}{display:flex;flex-direction:column}`)
  return rules.join('\n')
}