import { getMessage } from './useNaiveBridge'

function safeMessage() {
  try {
    return getMessage()
  } catch {
    return null
  }
}

export function useToast() {
  return {
    success: (content: string) => safeMessage()?.success(content),
    error: (content: string) => safeMessage()?.error(content, { duration: 6000 }),
    info: (content: string) => safeMessage()?.info(content),
    warning: (content: string) => safeMessage()?.warning(content),
  }
}
