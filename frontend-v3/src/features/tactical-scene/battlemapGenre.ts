export function battlemapGenre(ruleId?: string) {
  const key = String(ruleId || '').trim().toLowerCase()
  if (key.includes('wuxia') || key.includes('xianxia') || key.includes('jianghu')) {
    return 'wuxia'
  }
  if (key.includes('cyber') || key.includes('scifi') || key.includes('sci_fi') || key.includes('space')) {
    return 'cyberpunk'
  }
  if (key.includes('coc') || key.includes('cthulhu') || key.includes('noir') || key.includes('mystery') || key.includes('horror')) {
    return 'noir'
  }
  return 'fantasy'
}
