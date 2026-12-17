import { reactive } from 'vue'
import { describe, expect, it } from 'vitest'
import { useFormValidation } from '../useFormValidation'

describe('useFormValidation', () => {
  it('validates individual fields and entire schema', () => {
    const form = reactive({ name: '', level: 0 })
    const v = useFormValidation(form, {
      name: (val) => (!val.trim() ? 'required' : null),
      level: [
        (val) => (val < 1 ? 'min-1' : null),
        (val) => (val > 20 ? 'max-20' : null),
      ],
    })

    expect(v.isValid.value).toBe(true)
    expect(v.validateAll()).toBe(false)
    expect(v.errors.name).toBe('required')
    expect(v.errors.level).toBe('min-1')
    expect(v.touched.name).toBe(true)
    expect(v.hasErrors.value).toBe(true)

    form.name = 'Aria'
    form.level = 25
    expect(v.validateField('name')).toBe(true)
    expect(v.validateField('level')).toBe(false)
    expect(v.errors.level).toBe('max-20')

    form.level = 5
    expect(v.validateAll()).toBe(true)
    expect(v.isValid.value).toBe(true)
    expect(v.errors.name).toBe('')
    expect(v.errors.level).toBe('')
  })

  it('supports touch(), clearErrors(), and reset()', () => {
    const form = reactive({ title: '' })
    const v = useFormValidation(form, {
      title: (val) => (!val ? 'missing' : null),
    })

    expect(v.touched.title).toBe(false)
    v.touch('title')
    expect(v.touched.title).toBe(true)
    expect(v.errors.title).toBe('missing')

    v.clearErrors()
    expect(v.errors.title).toBe('')
    expect(v.touched.title).toBe(true)

    v.reset()
    expect(v.touched.title).toBe(false)
    expect(v.errors.title).toBe('')
  })
})
