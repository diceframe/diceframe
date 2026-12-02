import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest'
import { enableAutoUnmount, mount, flushPromises } from '@vue/test-utils'
import { i18n } from '@/i18n'
import { normalizeSettingsSection } from '@/utils/settingsSections'
import { searchSettings, settingsGroupFor } from '@/features/admin/settings/settingsSearch'
import {
  buildBadgeBackSvg,
  buildBadgeFrontSvg,
  buildBadgeMaskDataUrl,
} from '@/features/honors/badgeArtwork'
import HonorsPanel from '@/features/honors/HonorsPanel.vue'
import type {
  HonorsActiveCredential,
  HonorsBadgeDefinition,
  HonorsPublicCampaign,
  HonorsStateResponse,
  HonorsWallResponse,
} from '@/api/honors'

// Naive UI keeps a document-wide MutationObserver alive while mounted; unmount so it
// is disconnected before the test environment is torn down.
enableAutoUnmount(afterEach)

const sampleCatalog: HonorsBadgeDefinition[] = [
  {
    id: 'pioneer',
    shape: 'shield',
    wall_mode: 'listed',
    theme: 'starlight',
    craft: { 'zh-CN': '星尘深蓝珐琅 × 拉丝香槟金', en: 'Starlight Enamel × Brushed Gold' },
    name: { 'zh-CN': '先驱者', en: 'Pioneer' },
    subtitle: { 'zh-CN': '早期启航限量纪念', en: 'Early Voyage Edition' },
    description: { 'zh-CN': '先驱说明', en: 'Pioneer description' },
  },
  {
    id: 'voyage_mark',
    shape: 'compass',
    wall_mode: 'counter',
    theme: 'bronze',
    name: { 'zh-CN': '启航印记', en: 'Voyage Mark' },
    subtitle: { 'zh-CN': '全服活动纪念章', en: 'Community Milestone Mark' },
  },
  {
    id: 'core_dev',
    category: 'tribute',
    shape: 'octagon',
    wall_mode: 'listed',
    theme: 'amethyst',
    hide_when_locked: true,
    name: { 'zh-CN': '核心开发者', en: 'Core Developer' },
    description: { 'zh-CN': '核心开发者说明', en: 'Core developer description' },
  },
]

const voyageCampaign: HonorsPublicCampaign = {
  slug: 'voyage-launch',
  badge_id: 'voyage_mark',
  badge_ids: ['voyage_mark'],
  code: 'DF-CUXP-A87D-M9NY',
  title_zh: '启航庆典',
  title_en: 'Launch Celebration',
  summary_zh: '全服共庆新版本启航',
  summary_en: 'Community launch celebration',
  expires_at: null,
}

const duoCampaign: HonorsPublicCampaign = {
  slug: 'duo-gift',
  badge_id: 'voyage_mark,pioneer',
  badge_ids: ['voyage_mark', 'pioneer'],
  code: 'DF-DUO0-0001-0001',
  title_zh: '双重馈赠',
  title_en: 'Double Gift',
  summary_zh: '',
  summary_en: '',
  expires_at: 1764500000,
}

function holder(badges: string[]): HonorsActiveCredential {
  return {
    id: 'DF-0042',
    name: '星界旅人',
    badges,
    iat: 1764300000,
    featured_badge_id: badges[0],
    activated_at: 1764300000,
  }
}

function stateWith(active: HonorsActiveCredential | null): HonorsStateResponse {
  return {
    ok: true,
    catalog: sampleCatalog,
    active,
    remote_configured: false,
    redeem_url: 'https://diceframe.com/redeem',
  }
}

function wallWith(campaigns: HonorsPublicCampaign[]): HonorsWallResponse {
  return {
    ok: true,
    source: 'remote',
    page: 1,
    limit: 60,
    total: 0,
    items: [],
    counters: { voyage_mark: 12 },
    catalog: sampleCatalog,
    revoked: [],
    campaigns,
  }
}

/** A structurally valid (but unsigned) credential; the panel only peeks at the payload. */
function plaqueToken(id: string, name: string, badges: string[]): string {
  const json = JSON.stringify({ id, name, badges, iat: 1764300000 })
  const segment = btoa(String.fromCharCode(...new TextEncoder().encode(json)))
  return `DFB1.${segment}.${'A'.repeat(86)}`
}

async function openTokenEditor(wrapper: ReturnType<typeof mountPanel>) {
  await wrapper.findAll('button').find(btn => btn.text().includes('更新领取码'))!.trigger('click')
}

function mountPanel() {
  return mount(HonorsPanel, {
    global: {
      plugins: [i18n],
      stubs: {
        NModal: { template: '<div v-if="show" class="modal-stub"><slot /></div>', props: ['show'] },
      },
    },
  })
}

async function pasteCredentialAndActivate(wrapper: ReturnType<typeof mountPanel>) {
  await wrapper.find('input').setValue('DFB1.sample.signature')
  await wrapper.findAll('button').find(btn => btn.text().includes('点亮'))!.trigger('click')
  await flushPromises()
}

const honorsApiMocks = vi.hoisted(() => ({
  getHonorsState: vi.fn(),
  activateHonorsToken: vi.fn(),
  setFeaturedHonorBadge: vi.fn(),
  clearHonorsCredential: vi.fn(),
  getHonorsWall: vi.fn(),
}))

const confirmMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/honors', () => honorsApiMocks)

vi.mock('@/composables/useToast', () => ({
  useToast: () => ({
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
  }),
}))

vi.mock('@/composables/useConfirm', () => ({
  useConfirm: () => ({
    confirm: confirmMock,
  }),
}))

describe('honors settings wiring & artwork', () => {
  it('registers honors section and search entry', () => {
    expect(normalizeSettingsSection('honors')).toBe('honors')
    expect(settingsGroupFor('honors')).toBe('general')
    const results = searchSettings('勋章', 'zh-CN')
    expect(results.some(item => item.section === 'honors')).toBe(true)
  })

  it('builds distinct front/back SVG artwork and non-circular mask for shaped badges', () => {
    const front = buildBadgeFrontSvg(sampleCatalog[0], 'zh-CN', 'unit1', false)
    const back = buildBadgeBackSvg(sampleCatalog[0], {
      holderName: '星界旅人',
      holderId: 'NO. DF-0042',
      issuedLabel: 'ISSUED · 2026.11',
      awardedPrefix: '谨此授予',
      uid: 'unit1',
    })
    const mask = buildBadgeMaskDataUrl(sampleCatalog[0])

    expect(front).toContain('clip-unit1')
    expect(front).toContain('先驱者')
    expect(back).toContain('星界旅人')
    expect(back).toContain('NO. DF-0042')
    expect(mask).toContain('data:image/svg+xml')
  })
})

describe('HonorsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    confirmMock.mockReset()
    confirmMock.mockResolvedValue(true)
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
    const initialState: HonorsStateResponse = {
      ok: true,
      catalog: sampleCatalog,
      active: null,
      remote_configured: false,
      redeem_url: 'https://diceframe.com/redeem',
    }
    const initialWall: HonorsWallResponse = {
      ok: true,
      source: 'offline',
      page: 1,
      limit: 60,
      total: 0,
      items: [],
      counters: { voyage_mark: 12 },
      catalog: sampleCatalog,
      revoked: [],
      campaigns: [],
    }
    honorsApiMocks.getHonorsState.mockResolvedValue(initialState)
    honorsApiMocks.getHonorsWall.mockResolvedValue(initialWall)
  })

  it('renders showcase badges and activates an offline credential token', async () => {
    honorsApiMocks.activateHonorsToken.mockResolvedValue({
      ok: true,
      catalog: sampleCatalog,
      active: {
        id: 'DF-0042',
        name: '星界旅人',
        badges: ['pioneer'],
        iat: 1764300000,
        featured_badge_id: 'pioneer',
        activated_at: 1764300000,
      },
      remote_configured: false,
      redeem_url: 'https://diceframe.com/redeem',
    })

    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(HonorsPanel, {
      global: {
        plugins: [i18n],
        stubs: {
          NModal: { template: '<div v-if="show" class="modal-stub"><slot /></div>', props: ['show'] },
        },
      },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('先驱者')
    expect(wrapper.text()).toContain('12')

    const input = wrapper.find('input')
    await input.setValue('DFB1.sample.signature')
    const activateBtn = wrapper.findAll('button').find(btn => btn.text().includes('点亮'))
    expect(activateBtn).toBeTruthy()
    await activateBtn!.trigger('click')
    await flushPromises()

    expect(honorsApiMocks.activateHonorsToken).toHaveBeenCalledWith('DFB1.sample.signature')
    expect(wrapper.text()).toContain('星界旅人')
    expect(wrapper.text()).toContain('ID: DF-0042')
  })

  it('guides users to the website when pasting an event redemption code (DF-...)', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(HonorsPanel, {
      global: {
        plugins: [i18n],
        stubs: {
          NModal: { template: '<div v-if="show" class="modal-stub"><slot /></div>', props: ['show'] },
        },
      },
    })
    await flushPromises()

    const input = wrapper.find('input')
    await input.setValue('DF-CUXP-A87D-M9NY')
    expect(wrapper.find('.redeem-code-alert').exists()).toBe(true)
    expect(wrapper.find('.redeem-code-alert').text()).toContain('DFB1.')

    const activateBtn = wrapper.findAll('button').find(btn => btn.text().includes('点亮'))
    await activateBtn!.trigger('click')
    await flushPromises()

    expect(honorsApiMocks.activateHonorsToken).not.toHaveBeenCalled()
  })

  describe('campaign tip', () => {
    it('renders one line naming the claimable badge and linking to the coded redeem page', async () => {
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([voyageCampaign]))
      const wrapper = mountPanel()
      await flushPromises()

      const tip = wrapper.find('.honors-campaign-tip')
      expect(tip.text()).toContain('启航庆典')
      expect(tip.text()).toContain('可领取「启航印记」')
      expect(tip.find('.tip-counter').exists()).toBe(false)

      const link = tip.find('a')
      expect(link.attributes('href')).toContain(encodeURIComponent(voyageCampaign.code))
      expect(link.attributes('href')).toBe(`https://diceframe.com/redeem?code=${voyageCampaign.code}`)
      expect(link.attributes('target')).toBe('_blank')
      expect(link.attributes('rel')).toBe('noopener noreferrer')
    })

    it('names only the badges the active credential does not own yet', async () => {
      honorsApiMocks.getHonorsState.mockResolvedValue(stateWith(holder(['pioneer'])))
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([duoCampaign]))
      const wrapper = mountPanel()
      await flushPromises()

      const tip = wrapper.find('.honors-campaign-tip')
      expect(tip.text()).toContain('可领取「启航印记」')
      expect(tip.text()).not.toContain('先驱者')
    })

    it('follows the client language for the title and the badge list', async () => {
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([duoCampaign]))
      const chinese = mountPanel()
      await flushPromises()
      expect(chinese.find('.honors-campaign-tip').text()).toContain('双重馈赠 · 可领取「启航印记、先驱者」')

      // A missing English title falls back to the Chinese one.
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([{ ...voyageCampaign, title_en: '' }]))
      i18n.global.locale.value = 'en'
      const english = mountPanel()
      await flushPromises()
      expect(english.find('.honors-campaign-tip').text()).toContain('启航庆典 · Claimable: Voyage Mark')
    })

    it('hides a campaign once the active credential owns every badge it awards', async () => {
      honorsApiMocks.getHonorsState.mockResolvedValue(stateWith(holder(['pioneer', 'voyage_mark'])))
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([duoCampaign, voyageCampaign]))
      const wrapper = mountPanel()
      await flushPromises()

      expect(wrapper.find('.honors-campaign-tip').exists()).toBe(false)
    })

    it('disappears as soon as an activated credential covers the whole campaign', async () => {
      honorsApiMocks.activateHonorsToken.mockResolvedValue(stateWith(holder(['voyage_mark'])))
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([voyageCampaign]))
      const wrapper = mountPanel()
      await flushPromises()
      expect(wrapper.find('.honors-campaign-tip').exists()).toBe(true)

      await pasteCredentialAndActivate(wrapper)

      expect(wrapper.find('.honors-campaign-tip').exists()).toBe(false)
    })

    it('hides the campaign after it is dismissed and remembers the dismissal', async () => {
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([voyageCampaign]))
      const wrapper = mountPanel()
      await flushPromises()
      expect(wrapper.find('.honors-campaign-tip').exists()).toBe(true)

      await wrapper.find('[aria-label="不再提示此活动"]').trigger('click')

      expect(wrapper.find('.honors-campaign-tip').exists()).toBe(false)
      const remembered = localStorage.getItem('diceframe:honors:dismissedCampaigns')
      expect(JSON.parse(remembered || 'null')).toEqual(['voyage-launch'])
    })

    it('keeps a dismissed campaign hidden on the next visit', async () => {
      localStorage.setItem('diceframe:honors:dismissedCampaigns', JSON.stringify(['voyage-launch']))
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([voyageCampaign, duoCampaign]))
      const wrapper = mountPanel()
      await flushPromises()

      const tip = wrapper.find('.honors-campaign-tip')
      expect(tip.text()).toContain('双重馈赠')
      expect(tip.text()).not.toContain('启航庆典')
    })

    it('switches between several visible campaigns without growing beyond one line', async () => {
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([voyageCampaign, duoCampaign]))
      const wrapper = mountPanel()
      await flushPromises()

      const tip = wrapper.find('.honors-campaign-tip')
      expect(tip.find('.tip-counter').text()).toBe('1/2')
      expect(tip.text()).toContain('启航庆典')

      await tip.find('[aria-label="下一个活动"]').trigger('click')
      expect(tip.find('.tip-counter').text()).toBe('2/2')
      expect(tip.text()).toContain('双重馈赠')
      expect(tip.text()).not.toContain('启航庆典')

      await tip.find('[aria-label="上一个活动"]').trigger('click')
      expect(tip.find('.tip-counter').text()).toBe('1/2')

      // Dismissing the campaign under the cursor moves on to the remaining one.
      await tip.find('[aria-label="不再提示此活动"]').trigger('click')
      expect(tip.find('.tip-counter').exists()).toBe(false)
      expect(tip.text()).toContain('双重馈赠')
    })

    it('renders nothing when the wall has no campaigns', async () => {
      honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([]))
      const wrapper = mountPanel()
      await flushPromises()

      expect(wrapper.find('.honors-campaign-tip').exists()).toBe(false)
    })

    it('renders nothing when an older backend omits the campaigns field', async () => {
      const legacyWall = { ...wallWith([]), campaigns: undefined } as unknown as HonorsWallResponse
      honorsApiMocks.getHonorsWall.mockResolvedValue(legacyWall)
      const wrapper = mountPanel()
      await flushPromises()

      expect(wrapper.find('.honors-campaign-tip').exists()).toBe(false)
    })
  })

  describe('hide_when_locked badge', () => {
    it('keeps a locked badge out of the showcase while the wall filters still offer it', async () => {
      const wrapper = mountPanel()
      await flushPromises()

      const showcase = wrapper.find('.showcase-grid')
      expect(showcase.text()).not.toContain('核心开发者')
      expect(showcase.findAll('.showcase-item')).toHaveLength(2)

      // The showcase counts only what it lists, and drops a category left without badges.
      const filterBar = wrapper.find('.showcase-filter-bar').text()
      expect(filterBar).toContain('全部 (2)')
      expect(filterBar).not.toContain('特别致谢')

      expect(wrapper.find('.wall-filters').text()).toContain('核心开发者')
    })

    it('lists the badge in the showcase once the credential owns it', async () => {
      honorsApiMocks.activateHonorsToken.mockResolvedValue(stateWith(holder(['core_dev'])))
      const wrapper = mountPanel()
      await flushPromises()

      await pasteCredentialAndActivate(wrapper)

      const showcase = wrapper.find('.showcase-grid')
      expect(showcase.text()).toContain('核心开发者')
      expect(showcase.findAll('.showcase-item')).toHaveLength(3)
      expect(wrapper.find('.showcase-filter-bar').text()).toContain('全部 (3)')
      expect(wrapper.find('.showcase-filter-bar').text()).toContain('特别致谢')
    })
  })

  describe('plaque replace guard', () => {
    it('confirms before switching plaques and aborts on cancel', async () => {
      honorsApiMocks.getHonorsState.mockResolvedValue(stateWith(holder(['pioneer'])))
      const wrapper = mountPanel()
      await flushPromises()
      await openTokenEditor(wrapper)

      confirmMock.mockResolvedValue(false)
      await wrapper.find('input').setValue(plaqueToken('DF-7777', '另一张', ['voyage_mark']))
      const activateBtn = wrapper.findAll('button').find(btn => btn.text().includes('点亮'))
      await activateBtn!.trigger('click')
      await flushPromises()

      expect(confirmMock).toHaveBeenCalledTimes(1)
      const opts = confirmMock.mock.calls[0][0]
      expect(opts.title).toContain('换成另一张铭牌')
      expect(opts.content).toContain('DF-7777')
      expect(opts.content).toContain('DF-0042')
      expect(honorsApiMocks.activateHonorsToken).not.toHaveBeenCalled()
      // The previous plaque is still displayed.
      expect(wrapper.text()).toContain('ID: DF-0042')
    })

    it('warns with a distinct message when the same plaque arrives with fewer badges, then continues on confirm', async () => {
      honorsApiMocks.getHonorsState.mockResolvedValue(stateWith(holder(['pioneer', 'voyage_mark'])))
      honorsApiMocks.activateHonorsToken.mockResolvedValue(stateWith(holder(['pioneer'])))
      const wrapper = mountPanel()
      await flushPromises()
      await openTokenEditor(wrapper)

      const next = plaqueToken('DF-0042', '星界旅人', ['pioneer'])
      confirmMock.mockResolvedValue(true)
      await wrapper.find('input').setValue(next)
      const activateBtn = wrapper.findAll('button').find(btn => btn.text().includes('点亮'))
      await activateBtn!.trigger('click')
      await flushPromises()

      expect(confirmMock).toHaveBeenCalledTimes(1)
      expect(confirmMock.mock.calls[0][0].content).toContain('只显示 1 枚勋章')
      expect(honorsApiMocks.activateHonorsToken).toHaveBeenCalledWith(next)
    })

    it('activates without a prompt when no plaque is active yet', async () => {
      const wrapper = mountPanel()
      await flushPromises()

      const next = plaqueToken('DF-0042', '星界旅人', ['pioneer'])
      await wrapper.find('input').setValue(next)
      const activateBtn = wrapper.findAll('button').find(btn => btn.text().includes('点亮'))
      await activateBtn!.trigger('click')
      await flushPromises()

      expect(confirmMock).not.toHaveBeenCalled()
      expect(honorsApiMocks.activateHonorsToken).toHaveBeenCalledWith(next)
    })
  })

  it('renders stargazer star-crest SVG artwork with solaris palette', () => {
    const stargazer: HonorsBadgeDefinition = {
      id: 'stargazer',
      category: 'community',
      shape: 'star',
      wall_mode: 'counter',
      theme: 'solaris',
      name: { 'zh-CN': '点星人', en: 'Stargazer' },
      subtitle: { 'zh-CN': 'GitHub Star 纪念章', en: 'GitHub Star Tribute' },
    }
    const front = buildBadgeFrontSvg(stargazer, 'zh-CN', 'star-test')
    const back = buildBadgeBackSvg(stargazer, {
      holderName: '星界旅人',
      holderId: 'DF-0042',
      issuedLabel: '2026-12-01',
      awardedPrefix: '授予',
      uid: 'star-test',
    })
    const mask = buildBadgeMaskDataUrl(stargazer)

    expect(front).toContain('点星人')
    expect(front).toContain('#1d356e')
    expect(front).toContain('150,76 156.8,93.7')
    expect(back).toContain('DF-0042')
    expect(mask).toContain('M150%2012%20L196%2039')
  })

  it('routes stargazer campaign tip to /honors without pre-filling ?code= so the website Star unlock step is preserved', async () => {
    const starCampaign: HonorsPublicCampaign = {
      slug: 'github_star',
      badge_id: 'stargazer',
      badge_ids: ['stargazer'],
      code: 'DF-STAR-DICEFRAME',
      title_zh: '点亮 Star 领点星人勋章',
      title_en: 'Star on GitHub',
      summary_zh: '',
      summary_en: '',
      expires_at: null,
    }
    honorsApiMocks.getHonorsState.mockResolvedValue(stateWith(null))
    honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([starCampaign]))
    const wrapper = mountPanel()
    await flushPromises()
    const tipLink = wrapper.find('.honors-campaign-tip a.tip-link')
    expect(tipLink.exists()).toBe(true)
    expect(tipLink.attributes('href')).toBe('https://diceframe.com/honors')
    expect(tipLink.attributes('href')).not.toContain('DF-STAR-DICEFRAME')
    expect(wrapper.find('[data-testid="honors-campaign-code-box"]').exists()).toBe(false)
    expect(wrapper.find('.honors-campaign-tip').text()).not.toContain('DF-STAR-DICEFRAME')
  })

  it('renders website-style campaign banner with summary, public code box, and copy feedback', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([voyageCampaign]))
    const wrapper = mountPanel()
    await flushPromises()

    const banner = wrapper.find('[data-testid="honors-campaign-banner"]')
    expect(banner.exists()).toBe(true)
    expect(banner.text()).toContain('全服活动开放中')
    expect(banner.text()).toContain('长期开放')
    expect(banner.text()).toContain('全服共庆新版本启航')
    expect(banner.find('[data-testid="honors-campaign-code-box"]').text()).toContain('DF-CUXP-A87D-M9NY')

    await banner.find('[data-testid="honors-campaign-copy-code"]').trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith('DF-CUXP-A87D-M9NY')
    expect(banner.find('[data-testid="honors-campaign-copy-code"]').text()).toContain('已复制')
  })

  it('renders codeless self-claim campaigns without a code box and links directly to /redeem', async () => {
    const selfClaimCampaign: HonorsPublicCampaign = {
      slug: 'self_claim_pioneer',
      badge_id: 'pioneer',
      badge_ids: ['pioneer'],
      code: '',
      claim: true,
      title_zh: '先驱者限时领取',
      title_en: 'Pioneer Limited-Time Claim',
      summary_zh: '完成人机验证即可直接领取。',
      summary_en: 'Pass human check to claim.',
      expires_at: 1798761599,
    }
    honorsApiMocks.getHonorsWall.mockResolvedValue(wallWith([selfClaimCampaign]))
    const wrapper = mountPanel()
    await flushPromises()

    expect(wrapper.find('[data-testid="honors-campaign-code-box"]').exists()).toBe(false)
    const link = wrapper.find('.honors-campaign-tip a.tip-link')
    expect(link.attributes('href')).toBe('https://diceframe.com/redeem')
  })

  it('provides website honors wall links in both the cabinet and community wall headers', async () => {
    honorsApiMocks.getHonorsState.mockResolvedValue(stateWith(holder(['pioneer'])))
    const wrapper = mountPanel()
    await flushPromises()

    const cabinetLink = wrapper.find('[data-testid="honors-cabinet-website-wall-link"]')
    const wallLink = wrapper.find('[data-testid="honors-wall-website-link"]')
    expect(cabinetLink.exists()).toBe(true)
    expect(wallLink.exists()).toBe(true)
    expect(cabinetLink.attributes('href')).toBe('https://diceframe.com/honors')
    expect(wallLink.attributes('href')).toBe('https://diceframe.com/honors')
    expect(cabinetLink.attributes('target')).toBe('_blank')

    i18n.global.locale.value = 'en'
    await flushPromises()
    expect(cabinetLink.attributes('href')).toBe('https://diceframe.com/en/honors')
    expect(wallLink.attributes('href')).toBe('https://diceframe.com/en/honors')
  })
})
