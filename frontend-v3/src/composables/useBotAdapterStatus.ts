import { onBeforeUnmount, onMounted, ref } from 'vue'
import { pluginsApi } from '@/api/endpoints'

export function useBotAdapterStatus() {
  const installed = ref(false)
  const ready = ref(false)
  const name = ref('')
  let mounted = true

  async function load() {
    try {
      const res = await pluginsApi.list()
      if (!mounted) return
      const adapters = (res.plugins || []).filter(p => (
        p.plugin_type === 'channel-adapter'
        && Array.isArray(p.capabilities)
        && p.capabilities.includes('channel.group')
      ))
      const active = adapters.find(p => Boolean(p.running))
      const item = active || adapters[0]
      installed.value = adapters.length > 0
      ready.value = Boolean(active)
      name.value = String(item?.name || item?.id || '')
    } catch {
      if (mounted) {
        installed.value = false
        ready.value = false
        name.value = ''
      }
    }
  }

  onMounted(() => { void load() })
  onBeforeUnmount(() => { mounted = false })
  return { installed, ready, name, load }
}
