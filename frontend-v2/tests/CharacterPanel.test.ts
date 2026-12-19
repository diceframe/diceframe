import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { i18n } from '../src/i18n'
import CharacterPanel from '../src/components/CharacterPanel.vue'

describe('CharacterPanel portrait editing', () => {
  const player = {
    user_id: 'player-1',
    character_name: '艾琳',
    character_sheet: {
      portrait: { kind: 'builtin' as const, id: 'freeform_fantasy:1' },
      hp: 10,
      max_hp: 10,
      attributes: {},
      skills: [],
    },
  }

  it('emits only when the current player may edit the portrait', async () => {
    i18n.global.locale.value = 'zh-CN'
    const editable = mount(CharacterPanel, {
      global: { plugins: [i18n] },
      props: { player, ruleMeta: { rule_id: 'freeform_fantasy' }, portraitEditable: true },
    })
    const editButton = editable.get('button[title]')
    expect(editButton.attributes('title')).toContain('头像')
    await editButton.trigger('click')
    expect(editable.emitted('portrait-click')).toHaveLength(1)

    const readonly = mount(CharacterPanel, {
      global: { plugins: [i18n] },
      props: { player, ruleMeta: { rule_id: 'freeform_fantasy' }, portraitEditable: false },
    })
    expect(readonly.find('button[title]').exists()).toBe(false)
  })

  it('puts the same fixed-size decorative icon on the skills and equipment rows', () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CharacterPanel, { global: { plugins: [i18n] }, props: { player, ruleMeta: { rule_id: 'freeform_fantasy' } } })
    const rows = wrapper.findAll('.character-detail-block > summary')
    expect(rows.map(row => row.text())).toEqual(['技能', '装备与背包'])
    for (const row of rows) {
      const icon = row.get('svg.sidebar-row-icon')
      expect([icon.attributes('width'), icon.attributes('height'), icon.attributes('stroke-width'), icon.attributes('aria-hidden')]).toEqual(['16', '16', '1.5', 'true'])
    }
    wrapper.unmount()
  })

  it('does not invent an HP bar when HP is absent and keeps other real projections', () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CharacterPanel, {
      global: { plugins: [i18n] },
      props: {
        player: {
          user_id: 'player-no-hp',
          character_name: '无血条角色',
          character_sheet: {
            attributes: { insight: 4 },
            skills: ['调查'],
            equipment: [{ name: '旧钥匙' }],
          },
        },
        ruleMeta: { rule_id: 'freeform_story' },
      },
    })

    expect(wrapper.find('.character-vitals .hp').exists()).toBe(false)
    expect(wrapper.find('.character-vitals .hpbar').exists()).toBe(false)
    expect(wrapper.find('.character-attributes').text()).toContain('insight 4')
    expect(wrapper.text()).toContain('调查')
    expect(wrapper.text()).toContain('旧钥匙')
  })

  it('shows a resource without a maximum as a value, without a fake 0 maximum bar', () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CharacterPanel, {
      global: { plugins: [i18n] },
      props: {
        player: {
          user_id: 'player-resource',
          character_name: '资源角色',
          character_sheet: { resources: { focus: { current: 3 } } },
        },
        ruleMeta: { rule_id: 'freeform_story', resource_schema: [{ key: 'focus', label: '专注' }] },
      },
    })

    const vitals = wrapper.find('.character-vitals')
    expect(vitals.text()).toContain('专注')
    expect(vitals.text()).toContain('3')
    expect(vitals.text()).not.toContain('3 / 0')
    expect(vitals.find('.hpbar').exists()).toBe(false)
  })

  it('shows the supported damage formula and its fixed fallback in equipment details', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CharacterPanel, {
      global: { plugins: [i18n] },
      props: {
        player: {
          user_id: 'player-dice',
          character_name: '骰式角色',
          character_sheet: {
            attributes: {}, skills: [],
            equipment: [{ name: '长剑', type: 'weapon', damage: 7, damage_dice: '2d6+1', slot: 'main_hand' }],
          },
        },
        ruleMeta: { rule_id: 'dnd5e', mechanics: 'dnd5e_core' },
      },
    })
    await wrapper.get('.item-view-all').trigger('click')
    const details = document.body.querySelector('.item-detail-meta')
    expect(details?.textContent).toContain('2d6+1')
    expect(details?.textContent).not.toContain('(7)')
  })

  it('keeps the fixed damage label for non-dice equipment', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CharacterPanel, {
      global: { plugins: [i18n] },
      props: { player: { user_id: 'fixed', character_name: '固定值', character_sheet: { attributes: {}, skills: [], equipment: [{ name: '锤', damage: 7 }] } }, ruleMeta: { rule_id: 'freeform_fantasy' } },
    })
    await wrapper.get('.item-view-all').trigger('click')
    const details = Array.from(document.body.querySelectorAll('.item-detail-meta')).at(-1)
    expect(details?.textContent).toContain('伤害 7')
    wrapper.unmount()
  })
})

describe('CharacterPanel magic item rarity and attunement', () => {
  const sheet = {
    attributes: {}, skills: [],
    equipment: [
      { name: 'Chain Mail +1', item_ref: 'item:chain_mail_plus_1', type: 'armor', rarity: 'rare', requires_attunement: false },
      { name: 'Staff of Healing', item_ref: 'item:staff_of_healing', type: 'staff', rarity: 'rare', requires_attunement: true, attunement_requirement_text: '需由吟游诗人、牧师或德鲁伊同调' },
      { name: 'Ring of Fire Resistance', item_ref: 'item:ring_of_fire_resistance', type: 'ring', rarity: 'rare', requires_attunement: true },
      { name: 'Gauntlets of Ogre Power', item_ref: 'item:gauntlets_of_ogre_power', type: 'wondrous', rarity: 'uncommon', requires_attunement: true },
    ],
    inventory: [
      { name: 'Longsword', item_ref: 'item:longsword', type: 'weapon', rarity: 'none', requires_attunement: false },
      { name: 'Potion of Healing', item_ref: 'item:potion_of_healing', type: 'potion' },
    ],
    attunement: {
      // S0-ID1: live projections address the bound instance, not the bare ref.
      refs: ['item:staff_of_healing@inst-1'],
      capacity: 3,
      pending: ['item:ring_of_fire_resistance@inst-2'],
    },
  }
  const player = { user_id: 'player-magic', character_name: '法术装备', character_sheet: sheet }
  const ruleMeta = { rule_id: 'dnd2024_srd' }

  function chipFor(wrapper: ReturnType<typeof mount>, text: string) {
    return wrapper.findAll('.item-chip').find(chip => chip.text().includes(text))
  }
  function detailRow(name: string) {
    return Array.from(document.body.querySelectorAll('.item-detail-row'))
      .find(row => row.querySelector('.item-detail-name')?.textContent?.includes(name))
  }

  it('marks magic item chips with a rarity class and a localized title', () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CharacterPanel, {
      global: { plugins: [i18n] }, props: { player, ruleMeta },
    })

    const chain = chipFor(wrapper, 'Chain Mail +1')
    expect(chain?.classes()).toContain('rarity-rare')
    expect(chain?.attributes('title')).toBe('稀有')

    const staff = chipFor(wrapper, 'Staff of Healing')
    expect(staff?.classes()).toContain('rarity-rare')
    expect(staff?.attributes('title')).toContain('稀有')
    expect(staff?.attributes('title')).toContain('已同调')
    expect(staff?.attributes('title')).toContain('需由吟游诗人、牧师或德鲁伊同调')

    const sword = chipFor(wrapper, 'Longsword')
    expect(sword?.classes().some(name => name.startsWith('rarity-'))).toBe(false)
    expect(sword?.attributes('title')).toBeUndefined()

    const potion = chipFor(wrapper, 'Potion of Healing')
    expect(potion?.classes().some(name => name.startsWith('rarity-'))).toBe(false)
    expect(potion?.attributes('title')).toBeUndefined()
    wrapper.unmount()
  })

  it('shows rarity and attunement tags in the item details modal', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CharacterPanel, {
      global: { plugins: [i18n] }, props: { player, ruleMeta },
    })
    await wrapper.get('.item-view-all').trigger('click')

    const chain = detailRow('Chain Mail +1')
    expect(chain?.querySelector('.item-rarity-tag')?.textContent).toBe('稀有')
    expect(chain?.querySelector('.item-attunement-tag')).toBeNull()

    const staff = detailRow('Staff of Healing')
    expect(staff?.querySelector('.item-rarity-tag')?.textContent).toBe('稀有')
    expect(staff?.querySelector('.item-attunement-tag')?.textContent).toBe('已同调')
    expect(staff?.querySelector('.item-attunement-tag')?.classList.contains('attunement-attuned')).toBe(true)
    expect(staff?.querySelector('.item-attunement-tag')?.getAttribute('title')).toBe('需由吟游诗人、牧师或德鲁伊同调')

    const ring = detailRow('Ring of Fire Resistance')
    expect(ring?.querySelector('.item-attunement-tag')?.textContent).toBe('待同调')
    expect(ring?.querySelector('.item-attunement-tag')?.classList.contains('attunement-pending')).toBe(true)

    const gauntlets = detailRow('Gauntlets of Ogre Power')
    expect(gauntlets?.querySelector('.item-rarity-tag')?.textContent).toBe('非普通')
    expect(gauntlets?.querySelector('.item-attunement-tag')?.textContent).toBe('需同调')
    expect(gauntlets?.querySelector('.item-attunement-tag')?.classList.contains('attunement-required')).toBe(true)
    expect(gauntlets?.querySelector('.item-attunement-tag')?.getAttribute('title')).toBeNull()

    const sword = detailRow('Longsword')
    expect(sword?.querySelector('.item-rarity-tag')).toBeNull()
    expect(sword?.querySelector('.item-attunement-tag')).toBeNull()
    wrapper.unmount()
  })

  it('prefers attuned over pending when a ref is in both lists', async () => {
    i18n.global.locale.value = 'zh-CN'
    const both = {
      ...sheet,
      attunement: {
        refs: ['item:staff_of_healing'],
        capacity: 3,
        pending: ['item:staff_of_healing@inst-1'],
      },
    }
    const wrapper = mount(CharacterPanel, {
      global: { plugins: [i18n] },
      props: { player: { ...player, character_sheet: both }, ruleMeta },
    })
    await wrapper.get('.item-view-all').trigger('click')

    const staff = detailRow('Staff of Healing')
    expect(staff?.querySelector('.item-attunement-tag')?.textContent).toBe('已同调')
    wrapper.unmount()
  })
})
