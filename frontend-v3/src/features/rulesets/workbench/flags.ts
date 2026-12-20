import { isFlagEnabled } from '@/lib/flags'

/** Feature flag that lets CWB6 swap the legacy builder / advancement shells. */
export const WORKBENCH_FLAG = 'character_workbench'

export function isCharacterWorkbenchEnabled(): boolean {
  return isFlagEnabled(WORKBENCH_FLAG)
}
