export interface ThemeLayoutDirective {
  region: string
  hide?: boolean
  order?: number
}

interface RegionSpec {
  parent: string
  hide: boolean
  order: boolean
}

/** Region ids are a host contract: unknown ids and undeclared capabilities are ignored. */
const THEME_LAYOUT_REGIONS: Record<string, RegionSpec> = {
  // Hero and library carry core entry points (new game, join, retry, saves).
  'overview.hero': { parent: '.overview-main', hide: false, order: true },
  'overview.guide': { parent: '.overview-main', hide: true, order: true },
  'overview.featured': { parent: '.overview-main', hide: true, order: true },
  'overview.stats': { parent: '.overview-main', hide: true, order: true },
  'overview.library': { parent: '.overview-main', hide: false, order: true },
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
    if (spec.hide && directive.hide === true) rules.push(`${selector}{display:none!important}`)
    if (spec.order && typeof directive.order === 'number' && Number.isInteger(directive.order)) {
      const order = Math.max(ORDER_MIN, Math.min(ORDER_MAX, directive.order))
      rules.push(`${selector}{order:${order}!important}`)
      flexParents.add(spec.parent)
    }
  }
  for (const parent of flexParents) rules.unshift(`${parent}{display:flex;flex-direction:column}`)
  return rules.join('\n')
}