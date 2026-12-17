import { computed, reactive, type ComputedRef } from 'vue'

export type ValidationRule<TValue, TForm> = (
  value: TValue,
  form: TForm,
) => string | null | undefined

export type ValidationSchema<TForm extends Record<string, unknown>> = {
  [K in keyof TForm]?: ValidationRule<TForm[K], TForm> | Array<ValidationRule<TForm[K], TForm>>
}

export interface UseFormValidationReturn<TForm extends Record<string, unknown>> {
  errors: Record<keyof TForm, string>
  touched: Record<keyof TForm, boolean>
  isValid: ComputedRef<boolean>
  hasErrors: ComputedRef<boolean>
  validateField: <K extends keyof TForm>(field: K) => boolean
  validateAll: () => boolean
  touch: <K extends keyof TForm>(field: K) => void
  clearErrors: () => void
  reset: () => void
}

/**
 * Lightweight, typed form validation composable for Vue 3 forms.
 * Rules return an error message string (typically localized via `t(...)`) or null/undefined when valid.
 */
export function useFormValidation<TForm extends Record<string, unknown>>(
  form: TForm,
  schema: ValidationSchema<TForm>,
): UseFormValidationReturn<TForm> {
  const keys = Object.keys(schema) as Array<keyof TForm>
  const errors = reactive<Record<string, string>>({}) as Record<keyof TForm, string>
  const touched = reactive<Record<string, boolean>>({}) as Record<keyof TForm, boolean>

  for (const key of keys) {
    errors[key] = ''
    touched[key] = false
  }

  function validateField<K extends keyof TForm>(field: K): boolean {
    const rawRule = schema[field]
    if (!rawRule) {
      errors[field] = ''
      return true
    }
    const rules = Array.isArray(rawRule) ? rawRule : [rawRule]
    for (const rule of rules) {
      const msg = rule(form[field], form)
      if (msg) {
        errors[field] = msg
        return false
      }
    }
    errors[field] = ''
    return true
  }

  function touch<K extends keyof TForm>(field: K) {
    touched[field] = true
    validateField(field)
  }

  function validateAll(): boolean {
    let ok = true
    for (const key of keys) {
      touched[key] = true
      if (!validateField(key)) ok = false
    }
    return ok
  }

  function clearErrors() {
    for (const key of keys) errors[key] = ''
  }

  function reset() {
    for (const key of keys) {
      errors[key] = ''
      touched[key] = false
    }
  }

  const hasErrors = computed(() => keys.some(key => Boolean(errors[key])))
  const isValid = computed(() => !hasErrors.value)

  return {
    errors,
    touched,
    isValid,
    hasErrors,
    validateField,
    validateAll,
    touch,
    clearErrors,
    reset,
  }
}
