import { ref, type Ref } from 'vue'
import { errorMessage } from '@/api/client'

export interface UseAsyncActionOptions<TResult> {
  /** Guard against concurrent re-entry when already running (default: true). */
  preventConcurrent?: boolean
  /** Optional error callback (e.g. toast.error). */
  onError?: (message: string, err: unknown) => void
  /** Optional success callback. */
  onSuccess?: (result: TResult) => void
}

export interface UseAsyncActionReturn<TArgs extends unknown[], TResult> {
  loading: Ref<boolean>
  error: Ref<string>
  run: (...args: TArgs) => Promise<TResult | undefined>
  resetError: () => void
  invalidate: () => void
}

/**
 * Composable for async UI mutations and fetches with re-entrancy protection,
 * stale-response epoch cancellation, and normalized error handling.
 */
export function useAsyncAction<TArgs extends unknown[], TResult>(
  fn: (...args: TArgs) => Promise<TResult>,
  options: UseAsyncActionOptions<TResult> = {},
): UseAsyncActionReturn<TArgs, TResult> {
  const preventConcurrent = options.preventConcurrent ?? true
  const loading = ref(false)
  const error = ref('')
  let epoch = 0

  async function run(...args: TArgs): Promise<TResult | undefined> {
    if (preventConcurrent && loading.value) return undefined
    const current = ++epoch
    loading.value = true
    error.value = ''
    try {
      const result = await fn(...args)
      if (current !== epoch) return undefined
      options.onSuccess?.(result)
      return result
    } catch (err) {
      if (current !== epoch) return undefined
      const msg = errorMessage(err)
      error.value = msg
      options.onError?.(msg, err)
      return undefined
    } finally {
      if (current === epoch) loading.value = false
    }
  }

  function resetError() {
    error.value = ''
  }

  function invalidate() {
    epoch += 1
    loading.value = false
  }

  return { loading, error, run, resetError, invalidate }
}
