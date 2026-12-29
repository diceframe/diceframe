import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import ExternalAiPane from '../ExternalAiPane.vue'

const mocks = vi.hoisted(() => ({
  listTokens: vi.fn(),
  createToken: vi.fn(),
  revokeToken: vi.fn(),
  downloadSkill: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  mcpApi: {
    listTokens: mocks.listTokens,
    createToken: mocks.createToken,
    revokeToken: mocks.revokeToken,
    downloadSkill: mocks.downloadSkill,
  },
}))

const SAMPLE_LIST_RESPONSE = {
  ok: true,
  tokens: [
    {
      id: 'tok-1',
      label: 'My-Workstation-Token',
      owner_id: 'owner-1',
      domains: ['creator'],
      allow_write: true,
      allow_disclosure: false,
      allow_external: false,
      allow_destructive: false,
      created_at: '2026-12-29T08:00:00Z',
      last_seen_at: '2026-12-29T09:00:00Z',
      expires_at: '',
      expired: false,
    },
  ],
  available_domains: ['application', 'creator', 'games', 'lorebook', 'ruleset-core-dnd2024'],
  endpoint: '/api/mcp',
  skill_endpoint: '/api/mcp/skill',
  capabilities_endpoint: '/api/mcp/capabilities',
  client_configs: {
    http_mcp: {
      mcpServers: {
        diceframe: {
          type: 'http',
          url: 'https://dice.example.com/api/mcp',
          headers: { Authorization: 'Bearer <YOUR_DFMCP_TOKEN>' },
        },
      },
    },
    stdio_bridge: {
      mcpServers: {
        diceframe: {
          command: 'python',
          args: ['-m', 'src.mcp.stdio_bridge', '--url', 'https://dice.example.com/api/mcp'],
          env: { DICEFRAME_MCP_TOKEN: '<YOUR_DFMCP_TOKEN>' },
        },
      },
    },
    cli_and_skill: {
      env: {
        DICEFRAME_URL: 'https://dice.example.com',
        DICEFRAME_MCP_TOKEN: '<YOUR_DFMCP_TOKEN>',
      },
      fetch_skill_command: 'python -m src.mcp.cli --url https://dice.example.com skill --out SKILL.md',
      search_command: 'python -m src.mcp.cli --url https://dice.example.com search --domain creator',
    },
  },
}

describe('ExternalAiPane', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    setActivePinia(createPinia())
    mocks.listTokens.mockReset()
    mocks.createToken.mockReset()
    mocks.revokeToken.mockReset()
    mocks.downloadSkill.mockReset()
    mocks.listTokens.mockResolvedValue(SAMPLE_LIST_RESPONSE)
  })

  it('renders existing scoped tokens, endpoint URL, and switches integration tabs', async () => {
    const wrapper = mount(ExternalAiPane, {
      global: { plugins: [createPinia(), i18n] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('My-Workstation-Token')
    expect(wrapper.text()).toContain('https://dice.example.com')
    expect(wrapper.text()).toContain(SAMPLE_LIST_RESPONSE.client_configs.cli_and_skill.fetch_skill_command)
    // Ruleset-specific domains are hidden from global count
    expect(wrapper.text()).toContain('4')
  })

  it('copies the CLI commands from the server verbatim', async () => {
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    try {
      const wrapper = mount(ExternalAiPane, {
        global: { plugins: [createPinia(), i18n] },
      })
      await flushPromises()
      const copyButton = wrapper.findAll('button').find(btn => btn.text() === i18n.global.t('extAiCopySnippet'))
      expect(copyButton).toBeDefined()
      await copyButton!.trigger('click')
      await flushPromises()

      const cli = SAMPLE_LIST_RESPONSE.client_configs.cli_and_skill
      expect(writeText.mock.calls[0]?.[0].split('\n').filter(line => line.startsWith('python '))).toEqual([
        cli.fetch_skill_command,
        cli.search_command,
      ])
      wrapper.unmount()
    } finally {
      writeText.mockRestore()
    }
  })

  it('revokes a token after user confirmation', async () => {
    mocks.revokeToken.mockResolvedValue({ ok: true })
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(ExternalAiPane, {
      global: { plugins: [pinia, i18n] },
    })
    await flushPromises()

    const revokeBtn = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('extAiRevokeAction')))
    expect(revokeBtn).toBeTruthy()
    await revokeBtn!.trigger('click')
    await flushPromises()

    const toast = useToastStore()
    expect(toast.confirmReq?.danger).toBe(true)
    toast.settleConfirm(true)
    await flushPromises()

    expect(mocks.revokeToken).toHaveBeenCalledWith('tok-1')
    expect(wrapper.text()).not.toContain('My-Workstation-Token')
  })

  it('clears the freshly issued plaintext banner if that same token is revoked', async () => {
    mocks.createToken.mockResolvedValue({
      ok: true,
      token: 'dfmcp_fresh_plaintext_secret',
      entry: {
        id: 'tok-fresh',
        label: 'Fresh Agent',
        owner_id: 'owner-1',
        domains: ['creator'],
        allow_write: true,
        allow_disclosure: false,
        allow_external: false,
        allow_destructive: false,
        created_at: '2026-12-29T10:00:00Z',
        last_seen_at: '',
        expires_at: '',
        expired: false,
      },
      client_configs: SAMPLE_LIST_RESPONSE.client_configs,
    })
    mocks.revokeToken.mockResolvedValue({ ok: true })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(ExternalAiPane, {
      global: { plugins: [pinia, i18n] },
    })
    await flushPromises()

    const modal = wrapper.findComponent({ name: 'ExternalAiTokenModal' })
    modal.vm.$emit('submit', {
      label: 'Fresh Agent',
      domains: ['creator'],
      allow_write: true,
      allow_disclosure: false,
      allow_external: false,
      allow_destructive: false,
      expires_in_hours: null,
    })
    await flushPromises()

    expect(wrapper.text()).toContain('Fresh Agent')
    const freshInput = wrapper.find('input[readonly]')
    expect(freshInput.exists()).toBe(true)
    expect((freshInput.element as HTMLInputElement).value).toBe('dfmcp_fresh_plaintext_secret')

    const freshCard = wrapper.findAll('article').find(card => card.text().includes('Fresh Agent'))
    expect(freshCard).toBeTruthy()
    await freshCard!.find('button').trigger('click')
    await flushPromises()

    useToastStore().settleConfirm(true)
    await flushPromises()

    expect(mocks.revokeToken).toHaveBeenCalledWith('tok-fresh')
    expect(wrapper.find('input[readonly]').exists()).toBe(false)
  })
})
