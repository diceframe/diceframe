/**
 * Travelling spring pill indicator for segmented controls and opted-in tab
 * strips (`[data-pill-group]`). Borrows the chosen button's computed fill and
 * radius so every control keeps its own visual styling and degrades cleanly
 * under reduced motion or before first measure.
 */

const GROUP = '[data-pill-group]'
const CHOSEN = '[data-on], [aria-pressed="true"], [aria-selected="true"]'
const PILL_CLASS = 'df-motion-pill'

const pills = new WeakMap<HTMLElement, HTMLElement>()
const dirty = new Set<HTMLElement>()
let scheduled = false
let installed = false

function place(group: HTMLElement): void {
  if (!group.isConnected) return
  if (document.documentElement.dataset.effects === 'low') {
    group.removeAttribute('data-pill-ready')
    const existing = pills.get(group)
    if (existing) existing.style.opacity = '0'
    return
  }
  const chosen = group.querySelector<HTMLElement>(CHOSEN)
  let pill = pills.get(group) ?? null
  if (!chosen || chosen.offsetParent === null) {
    group.removeAttribute('data-pill-ready')
    if (pill) pill.style.opacity = '0'
    return
  }

  const first = !pill || !pill.isConnected
  if (first) {
    pill = document.createElement('span')
    pill.className = PILL_CLASS
    pill.setAttribute('aria-hidden', 'true')
    if (getComputedStyle(group).position === 'static') group.style.position = 'relative'
    group.appendChild(pill)
    pills.set(group, pill)
  }
  if (!pill) return

  const savedTransition = chosen.style.transition
  chosen.style.transition = 'none'
  group.removeAttribute('data-pill-ready')
  const look = getComputedStyle(chosen)
  pill.style.backgroundImage = look.backgroundImage
  pill.style.backgroundColor = look.backgroundColor
  pill.style.boxShadow = look.boxShadow
  pill.style.borderRadius = look.borderRadius

  const from = group.getBoundingClientRect()
  const to = chosen.getBoundingClientRect()
  const width = chosen.offsetWidth || to.width
  const height = chosen.offsetHeight || to.height
  const x = to.left + to.width / 2 - width / 2 - from.left - group.clientLeft + group.scrollLeft
  const y = to.top + to.height / 2 - height / 2 - from.top - group.clientTop + group.scrollTop

  if (first) pill.style.transition = 'none'
  pill.style.width = `${width}px`
  pill.style.height = `${height}px`
  pill.style.translate = `${x}px ${y}px`
  pill.style.opacity = '1'
  group.setAttribute('data-pill-ready', '')
  void chosen.offsetWidth
  chosen.style.transition = savedTransition
  if (first) {
    void pill.offsetWidth
    pill.style.transition = ''
  }
}

function flush(): void {
  scheduled = false
  const groups = [...dirty]
  dirty.clear()
  for (const group of groups) place(group)
}

function scheduleGroup(group: HTMLElement | null): void {
  if (!group) return
  dirty.add(group)
  if (!scheduled) {
    scheduled = true
    window.requestAnimationFrame(flush)
  }
}

export function refreshAllPills(): void {
  if (typeof document === 'undefined') return
  for (const group of document.querySelectorAll<HTMLElement>(GROUP)) {
    scheduleGroup(group)
  }
}

export function installPills(): void {
  if (installed || typeof window === 'undefined' || typeof document === 'undefined') return
  if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  installed = true

  const observer = new MutationObserver((records) => {
    for (const record of records) {
      const target = record.target instanceof Element ? record.target : record.target.parentElement
      if (target?.classList.contains(PILL_CLASS)) continue
      const group = target?.closest<HTMLElement>(GROUP) ?? null
      if (group) scheduleGroup(group)
      if (record.type === 'childList') {
        for (const node of record.addedNodes) {
          if (!(node instanceof HTMLElement)) continue
          if (node.matches(GROUP)) scheduleGroup(node)
          for (const nested of node.querySelectorAll<HTMLElement>(GROUP)) scheduleGroup(nested)
        }
      }
    }
  })

  observer.observe(document.body, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['data-on', 'aria-pressed', 'aria-selected', 'class'],
  })

  window.addEventListener('resize', refreshAllPills, { passive: true })
  refreshAllPills()
}
