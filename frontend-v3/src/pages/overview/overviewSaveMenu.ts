import { Download, ImagePlus, Pause, Play, RefreshCw, RotateCcw, Trash2 } from 'lucide-vue-next'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'

export interface SaveMoreMenuOptions {
  paused: boolean
  t: (key: string) => string
  onPause: () => void
  onCover: () => void
  onExport: () => void
  onRestart: () => void
  onReset: () => void
  onDelete: () => void
}

/** Build the per-save "more actions" menu items rendered by Overview save cards. */
export function buildSaveMoreItems(options: SaveMoreMenuOptions): DfMoreMenuItem[] {
  const { paused, t } = options
  return [
    {
      id: 'pause',
      label: paused ? t('resume') : t('pause'),
      icon: paused ? Play : Pause,
      onSelect: options.onPause,
    },
    { id: 'cover', label: t('changeCover'), icon: ImagePlus, onSelect: options.onCover },
    { id: 'export', label: t('export'), icon: Download, onSelect: options.onExport },
    { id: 'restart', label: t('restartAdventure'), icon: RefreshCw, onSelect: options.onRestart },
    { id: 'reset', label: t('reset'), icon: RotateCcw, onSelect: options.onReset },
    { id: 'delete', label: t('delete'), icon: Trash2, danger: true, dividerBefore: true, onSelect: options.onDelete },
  ]
}
