import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createI18n } from 'vue-i18n'
import zhCN from '@/i18n/locales/zh-CN.json'
import en from '@/i18n/locales/en.json'
import PlayRoundFailureBanner from '../PlayRoundFailureBanner.vue'
import { gameSseRefreshScope } from '@/composables/gameSse'
import type { RoundFailureDiagnostic } from '@/api/types'

const pushMock = vi.fn()
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: pushMock }),
}))

const copyToClipboardMock = vi.fn().mockResolvedValue(true)
vi.mock('@/lib/browser', () => ({
  copyToClipboard: (...args: unknown[]) => copyToClipboardMock(...args),
}))

function makeI18n() {
  return createI18n({
    legacy: false,
    locale: 'zh-CN',
    fallbackLocale: 'en',
    messages: { 'zh-CN': zhCN, en },
  })
}

const SAMPLE_FAILURE: RoundFailureDiagnostic = {
  failure_id: 'fail-001',
  stage: 'check_planner',
  failure_reason: 'llm_timeout',
  error_code: 'ROUND_PROCESSING_FAILED',
  message: '独立检定模型响应超时，本轮已退回行动阶段，已保留已提交的行动，请重试或检查中转站连通性',
  rolled_back: true,
  round: 5,
  occurred_at: '2026-12-27T05:09:17Z',
  timeout_seconds: 120,
  http_status: 504,
  provider: 'my-relay',
  model: 'gemini-3.8-flash',
  upstream_summary: '504 Gateway Time-out',
}

describe('PlayRoundFailureBanner', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    pushMock.mockReset()
    copyToClipboardMock.mockReset()
    copyToClipboardMock.mockResolvedValue(true)
    sessionStorage.clear()
  })

  it('renders persistent diagnostics for GM, expands details, copies, retries, and navigates to settings', async () => {
    const wrapper = mount(PlayRoundFailureBanner, {
      props: {
        gameKey: 'web|test|bot',
        failure: SAMPLE_FAILURE,
        isGm: true,
        hasSubmittedActions: true,
      },
      global: { plugins: [makeI18n()] },
    })

    expect(wrapper.find('[data-testid="play-round-failure-banner"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('独立检定模型响应超时')
    expect(wrapper.text()).toContain('HTTP 504')
    expect(wrapper.text()).toContain('gemini-3.8-flash')
    expect(wrapper.find('[data-testid="round-failure-details"]').exists()).toBe(false)

    await wrapper.get('[data-testid="round-failure-toggle-details"]').trigger('click')
    const details = wrapper.get('[data-testid="round-failure-details"]')
    expect(details.text()).toContain('my-relay')
    expect(details.text()).toContain('504 Gateway Time-out')

    await wrapper.get('[data-testid="round-failure-copy-btn"]').trigger('click')
    expect(copyToClipboardMock).toHaveBeenCalledTimes(1)
    expect(String(copyToClipboardMock.mock.calls[0][0])).toContain('gemini-3.8-flash')

    await wrapper.get('[data-testid="round-failure-retry-btn"]').trigger('click')
    expect(wrapper.emitted('retry-advance')).toHaveLength(1)

    await wrapper.get('[data-testid="round-failure-settings-btn"]').trigger('click')
    expect(pushMock).toHaveBeenCalledWith('/settings')
  })

  it('hides GM-only controls for regular players', () => {
    const wrapper = mount(PlayRoundFailureBanner, {
      props: {
        gameKey: 'web|test|bot',
        failure: {
          failure_id: 'fail-guest',
          stage: 'check_planner',
          failure_reason: 'llm_timeout',
          error_code: 'ROUND_PROCESSING_FAILED',
          message: '独立检定模型响应超时',
          rolled_back: true,
          round: 5,
          timeout_seconds: 120,
        },
        isGm: false,
        hasSubmittedActions: true,
      },
      global: { plugins: [makeI18n()] },
    })

    expect(wrapper.find('[data-testid="play-round-failure-banner"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="round-failure-retry-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="round-failure-settings-btn"]').exists()).toBe(false)
  })

  it('dismisses the current failure_id and reappears when a newer failure arrives', async () => {
    const wrapper = mount(PlayRoundFailureBanner, {
      props: {
        gameKey: 'web|test|bot',
        failure: SAMPLE_FAILURE,
        isGm: true,
      },
      global: { plugins: [makeI18n()] },
    })

    await wrapper.get('[data-testid="round-failure-dismiss-btn"]').trigger('click')
    expect(wrapper.find('[data-testid="play-round-failure-banner"]').exists()).toBe(false)

    await wrapper.setProps({
      failure: { ...SAMPLE_FAILURE, failure_id: 'fail-002' },
    })
    expect(wrapper.find('[data-testid="play-round-failure-banner"]').exists()).toBe(true)
  })

  it('dismisses anonymous failures even when failure_id is empty', async () => {
    const wrapper = mount(PlayRoundFailureBanner, {
      props: {
        gameKey: 'web|test|bot',
        failure: {
          failure_id: '',
          stage: 'narration',
          message: '剧情生成失败',
        },
        isGm: false,
      },
      global: { plugins: [makeI18n()] },
    })

    expect(wrapper.find('[data-testid="play-round-failure-banner"]').exists()).toBe(true)
    await wrapper.get('[data-testid="round-failure-dismiss-btn"]').trigger('click')
    expect(wrapper.find('[data-testid="play-round-failure-banner"]').exists()).toBe(false)
  })

  it('maps round_failed SSE event to a narrow detail refresh', () => {
    expect(gameSseRefreshScope('round_failed')).toEqual(['detail'])
  })
})
