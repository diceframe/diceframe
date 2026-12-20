import { ref } from 'vue'

const STORAGE_KEY = 'df_v3_attr_label_en'

function loadInitial(): boolean {
  try {
    return typeof localStorage !== 'undefined' && localStorage.getItem(STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

const preferEnglishAttr = ref<boolean>(loadInitial())

export function useAttrLabelPref() {
  function setPreferEnglishAttr(next: boolean) {
    preferEnglishAttr.value = next
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(STORAGE_KEY, next ? '1' : '0')
      }
    } catch { /* ignore */ }
  }

  function togglePreferEnglishAttr() {
    setPreferEnglishAttr(!preferEnglishAttr.value)
  }

  return {
    preferEnglishAttr,
    setPreferEnglishAttr,
    togglePreferEnglishAttr,
  }
}
